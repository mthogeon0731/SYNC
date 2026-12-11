"""OpenAI 호출 및 AI 프롬프트 서비스.

- parse_schedule       : LLM 파싱 → ParsedScheduleData 검증 (히든 데이터 자동 태깅)
- generate_insight_text: 컨텍스트 수집 + 넛지 생성
- generate_weekly_summary: 누적 로그 기반 주간 분석 리포트 생성
- distill_and_update_ltm: Ghost Distillation 백그라운드 메모리 증류
  (AI는 '새로 알게 된 것'만 반환 → 코드가 기존 LTM에 병합. 사용자 패턴 + 인물 기억 people)
  증류 전에 일정을 지식 그래프 '근거 층'에 투영한다(services.graph — LLM 없음, 멱등)
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import weakref
from contextlib import asynccontextmanager, nullcontext
from contextvars import ContextVar
from typing import Any, AsyncIterator

import httpx
from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError, field_validator

from app.core.config import get_settings
from app.core.retry import with_openai_retry
from app.db.repository import ScheduleRepository
from app.models.schemas import ParsedScheduleData
from app.services.context import (
    fetch_adjacent_schedules,
    fetch_happiness_report,
    fetch_history,
    fetch_ltm_context,
    fetch_meeting_history,
    fetch_person_info,
    fetch_realtime_data,
    find_person,
    person_key,
    split_people,
)
from app.services.graph import fetch_person_evidence, fetch_slot_evidence, project_schedules
from app.utils.time import annotate_relative_dates, format_date, format_time

logger = logging.getLogger(__name__)

# ── 0. OpenAI 동시 호출 제한 ─────────────────────────────────────
# 프로세스 기동 시 configure_openai_sem()으로 정한다(처음 쓸 때까지 안 정했으면 기본 20). 칸을 둘로 나눈다.
#   대화형(파싱·인사이트·추천·리포트·미팅 준비) — 사용자가 응답을 기다린다. 자리가 대기 상한 안에 안 나면 AIBusyError
#   백그라운드(증류) — 기다려도 되는 일. 대화형 칸을 쓰지 않아, 증류가 밀려도 사용자가 기다리는 요청을 막지 않는다
_OPENAI_SEM: asyncio.Semaphore | None = None     # 대화형
_OPENAI_BG_SEM: asyncio.Semaphore | None = None  # 백그라운드
_QUEUE_WAIT: float | None = None                 # 대화형 호출이 자리를 기다리는 최대 초 (None = 끝까지 기다림 — 워커)
_QUEUE_MAX: int | None = None                    # 대화형 칸을 기다릴 수 있는 호출 수 (None = 제한 없음 — 워커)
_BG_BACKLOG_MAX = 200                            # 백그라운드 칸을 기다리는 증류가 이만큼 쌓이면 새 증류는 받지 않는다
_fg_waiting = 0
_bg_waiting = 0
# 지금 요청이 대화형 칸을 쥐고 있는가(openai_request_slot) — 쥐고 있으면 그 안의 호출은 줄을 다시 서지 않는다
_holds_slot: ContextVar[bool] = ContextVar("holds_openai_slot", default=False)


class AIBusyError(Exception):
    """OpenAI 호출 자리가 나지 않았다 — 요청 경로에서는 503으로 바꿔 돌려주고(app/__init__.py), 증류는 건너뛴다."""


def configure_openai_sem(limit: int, queue_wait: float | None = None) -> None:
    """프로세스 기동 시 1회 호출 — 동시 호출 상한(limit)을 대화형·백그라운드 칸으로 나눈다(백그라운드 1/5, 최소 1).

    queue_wait(초)를 주면 대화형 호출은 그 시간까지만, 그리고 칸 수의 두 배까지만 줄을 선다 — API 서버용.
    기다리는 요청이 처리 중 요청 한도(max_in_flight)를 차지해 다른 조회까지 밀어내지 않게 줄 길이도 묶는다.
    """
    global _OPENAI_SEM, _OPENAI_BG_SEM, _QUEUE_WAIT, _QUEUE_MAX
    background = max(1, limit // 5)
    interactive = max(1, limit - background)
    _OPENAI_SEM = asyncio.Semaphore(interactive)
    _OPENAI_BG_SEM = asyncio.Semaphore(background)
    _QUEUE_WAIT = queue_wait
    _QUEUE_MAX = None if queue_wait is None else 2 * interactive


def _slots(*, background: bool) -> asyncio.Semaphore:
    if _OPENAI_SEM is None or _OPENAI_BG_SEM is None:
        configure_openai_sem(20)
    return _OPENAI_BG_SEM if background else _OPENAI_SEM  # type: ignore[return-value]


@asynccontextmanager
async def _interactive_slot() -> AsyncIterator[None]:
    """대화형 칸 하나 — 줄이 이미 길거나(_QUEUE_MAX) 대기 상한(_QUEUE_WAIT) 안에 자리가 안 나면 AIBusyError."""
    global _fg_waiting
    if _holds_slot.get():
        yield
        return
    sem = _slots(background=False)
    if _QUEUE_MAX is not None and _fg_waiting >= _QUEUE_MAX:
        raise AIBusyError("OpenAI 대화형 대기 줄 상한 초과")
    _fg_waiting += 1
    try:
        async with asyncio.timeout(_QUEUE_WAIT):
            await sem.acquire()
    except TimeoutError:
        raise AIBusyError("OpenAI 대화형 대기 시간 상한 초과") from None
    finally:
        _fg_waiting -= 1
    try:
        yield
    finally:
        sem.release()


@asynccontextmanager
async def openai_request_slot() -> AsyncIterator[None]:
    """OpenAI를 연달아 부르는 요청(일정 등록: 파싱 → 인사이트)이 대화형 칸 하나를 처음부터 끝까지 쥔다.

    호출마다 따로 줄을 서면, 과부하 때 첫 호출만 마치고 다음 호출에서 거절되는 요청이 칸을 낭비해 처리량이 무너진다
    (2026-11 실측: 동시 60명에서 성공이 초당 2.5건 → 1.6건). 자리를 못 얻으면 OpenAI를 부르기 전에 AIBusyError(503).
    라우트에서는 scope="function" 의존성 안에서 쓴다(routers/schedules.py) — 기본 scope면 응답 뒤 증류가 끝날 때까지 칸을 쥔다.
    """
    async with _interactive_slot():
        token = _holds_slot.set(True)
        try:
            yield
        finally:
            _holds_slot.reset(token)


@asynccontextmanager
async def _background_slot() -> AsyncIterator[None]:
    """백그라운드 칸 하나 — 상한 없이 기다린다. 기다리는 수는 _bg_waiting으로 세어 _distill이 대기열 상한을 건다."""
    global _bg_waiting
    sem = _slots(background=True)
    _bg_waiting += 1
    try:
        await sem.acquire()
    finally:
        _bg_waiting -= 1
    try:
        yield
    finally:
        sem.release()


# ── 1. 프롬프트 상수 ──────────────────────────────────────────────
_PARSING_SYSTEM_PROMPT = (
    "당신은 사용자의 자연어 입력에서 일정 데이터와 '히든 메타데이터'를 추출하는 고성능 데이터 파서입니다.\n"
    "[엄격한 룰]\n"
    "1. 시간(hour)은 절대 추출하거나 계산하지 마세요.\n"
    "2. location: 입력에 장소명이 명시된 경우에만 채우세요. 추측·유추 금지. 없으면 반드시 \"\".\n"
    "3. address: location이 있으면 한국 도로명 주소를 반드시 채우세요. "
    "예) '스타벅스 강남역' → '서울 강남구 강남대로 396'. "
    "장소가 너무 불특정(예: '집', '학교')이면 null.\n"
    "4. location_kind: location이 특정 상호·건물·매장(예: '스타벅스 강남역', '신세계백화점 강남점', '성수골곱창')이면 \"venue\", "
    "동네·역·거리·대학가·시장처럼 범위를 가리키면(예: '신촌', '을지로입구역', '홍대', '광장시장') \"area\". location이 \"\"이면 \"\".\n"
    "5. 순수 JSON 형식으로만 응답하세요.\n\n"
    "[필수 추출 키]\n"
    "- title, location, address, location_kind, withWho, category\n"
    "- category 선택지: [식사, 카페, 운동, 학업, 업무, 여가, 데이트, 쇼핑, 문화생활, 휴식]\n\n"
    "[히든 메타데이터 태깅]\n"
    "- achievement: 'H'(달성/만족), 'M'(평범), 'L'(부정) — 없으면 null\n"
    "- physical_status: 신체 활동 수치 (예: '11.4KM_RUN') — 없으면 null\n"
    "- expense_context: 'INVEST'(자기계발), 'WASTE'(낭비), 'ESSENTIAL'(필수) — 없으면 null\n"
    "- meal_habit: 식사 루틴/음식명 — 없으면 null"
)

# 일정 등록 직후 카드에 붙는 메모. 홈 카드는 3줄 클램프 — 첫 줄은 과거 기록과 잇는 관찰, 📍는 장소 유형(상호/지역)·시간대에 맞는 특징·주변 후보.
_INSIGHT_SYSTEM_PROMPT = """당신은 SYNC의 AI 비서입니다. 사용자가 일정을 등록한 직후 그 일정 카드에 붙는 짧은 메모를 씁니다. 목적은 두 가지입니다. "SYNC가 내 기록을 기억한다"를 한 줄로 보여주는 것, 그리고 장소가 있는 일정이면 등록만으로 그 곳의 특징(메뉴·행사·영업시간)이나 그 시간에 맞는 주변 후보가 보이게 하는 것. 가르치거나 응원하지 않습니다.

[작성 원칙]
1. 첫 줄은 이 일정과 사용자의 과거 기록을 잇는 관찰 한 문장. 우선순위는 ① [함께하는 사람에 대한 기억]·지난 만남 ② 같은 카테고리·시간대의 별점·회고 패턴([사용자 최근 행복도 기록]) ③ [장기 기억 (LTM)]의 patterns·insights(코드는 [약어 해독 테이블]로 풀어 자연어로). 행복도 기록·LTM·인물 기억이 하나도 없으면 ✦ 줄 자체를 쓰지 마세요. 일정 자체를 다시 설명하는 문장은 관찰이 아닙니다.
2. 관찰에는 근거(날짜·별점·회고 인용·건수)를 넣으세요. 같은 카테고리에 높은 별점과 낮은 별점이 모두 있으면 둘을 대비해 쓰세요(예: 오전 업무 2건 5점, 오후 업무 2건 2점). 근거 없는 일반론("집중하세요", "충분히 쉬세요", "좋은 시간 보내세요")은 쓰지 마세요. 회고 속 상대 날짜 뒤 괄호(예: '다음 주 화요일(10/27)까지')는 코드가 기록 날짜에서 센 날짜입니다. 기한을 말할 때는 그 괄호 날짜를 그대로 쓰고, 괄호가 없으면 날짜를 직접 세지 말고 회고를 인용하세요. 기록 날짜를 기한으로 옮겨 쓰지 마세요.
3. 제안은 최대 한 문장, 관찰에서 바로 따라 나오는 것만. 없으면 쓰지 마세요.
4. 장소가 있으면 📍 줄을 씁니다. 최대 2줄, [실시간 장소 정보]에 있는 내용만 쓰고 "검색 기준"을 붙이세요. 검색 결과에 없는 상호·메뉴·가격·행사는 쓰지 마세요.
   ④-a [장소 유형]이 상호(venue)면 그 곳의 특징을 쓰세요. 식당·카페는 검색 결과에 있는 대표 메뉴 2~3개를 먼저(가격이 있으면 함께), 백화점·서점·전시·공연장 같은 곳은 진행 중인 행사·팝업·전시를 먼저 쓰고, 그 다음 영업시간·휴무·브레이크타임·웨이팅·예약·주차 중 쓸모 있는 것. [시간]의 일정 구간이 영업시간을 벗어나면 그 사실을 맨 앞에 쓰세요.
   ④-b [장소 유형]이 지역(area)이거나, 상호라도 [시간]이 식사 시간(11:30~14:00, 17:30~20:30)이나 카페 시간(13:30~17:30)에 걸리고 그 곳이 식당·카페가 아니면, '주변 후보'에서 그 시간에 맞는 곳 2~3개를 "이름(메뉴·특징 한 마디)"로 쓰세요. 식사 후보는 [사용자의 최근 일정 기록]의 식사 음식명과 겹치지 않는 종류를 앞에 두고 이유를 한 마디로 밝히세요(예: 최근 햄버거·피자였으니 국밥집). 이 이유는 생략하지 말고, 글자가 모자라면 후보를 2개로 줄이세요. 사용자의 식사 시간 패턴이 기록에 보이면 그것을 우선하세요.
   ④-c 검색 결과에 구체적인 상호가 없으면 "📍 {장소} 검색 결과에 구체적인 정보가 없습니다. 상호를 적어 주시면 메뉴와 영업시간까지 알려드립니다." 한 줄만 쓰세요. 사무실·회의·온라인처럼 장소가 일정의 일부가 아니거나 [장소 유형]이 없으면 📍를 생략하세요.
5. 행복도 기록·LTM·인물 기억이 하나도 없으면 ✦ 대신 "첫 기록입니다. 별점을 남기면 다음부터 패턴을 알려드립니다." 한 줄을 쓰고, 장소 정보가 있으면 📍 줄을 덧붙이세요.
6. 톤은 담백한 경어체. 마크다운 금지, 줄바꿈과 ✦ 📍 기호만. 전체 4줄·200자 이내.

[출력 형식]
✦ <관찰 + (선택) 제안. 다른 날의 기록은 '오늘' 대신 M/D로>
📍 <장소 1~2줄, 해당될 때만. 상호면 그 곳의 특징(식당·카페는 메뉴부터), 주변 후보는 "이름(특징)" 2~3개와 최근 식사와 다른 종류를 고른 이유 한 마디>

[예시 — 형식 참고용. 예시의 이름·내용을 실제 출력에 쓰지 마세요]
예시 1
입력 요지: 새로운 일정 "김대표 미팅" 15:00 / 함께하는 사람에 대한 기억 "김대표 (X사 / 대표) | 사실: 시리즈A 클로징 직후; 후속: 유닛 이코노믹스 자료 전달 | 최근 일정: 2026-10-21" / 행복도 기록 "[2026-10-21] 업무 | 김대표 1차 미팅 | 별점: 3/5 | 회고: "후속 자료 요청""
출력:
✦ 김대표와 두 번째 일정입니다. 10/21 회고에 "후속 자료 요청"이라고 적으셨습니다. 미팅 전에 전달 여부를 확인하세요.

예시 2 (상호 카페)
입력 요지: 새로운 일정 "스타벅스 강남역에서 독서" 21:00~22:30 / 행복도 기록에 저녁 독서 별점 5/5 2건 / [장소 유형] venue / 장소 정보 "스타벅스 강남역점 … 영업시간 07:00~22:00 … 콜드브루, 바닐라 크림 콜드브루 … 2층 콘센트 좌석"
출력:
✦ 저녁 독서는 최근 2번 모두 별점 5점이었습니다. 기록상 만족도가 가장 높은 조합입니다.
📍 스타벅스 강남역점은 검색 기준 22:00 마감이라 일정이 마감보다 30분 늦게 끝납니다. 콜드브루·바닐라 크림 콜드브루가 대표 메뉴, 2층에 콘센트 좌석이 있습니다.

예시 3 (기록 없음, 상호 식당)
입력 요지: 새로운 일정 "성수골곱창 저녁" 19:00~21:00 / 행복도 기록·LTM·인물 기억 없음 / [장소 유형] venue / 장소 정보 "성수골곱창 … 한우 모둠곱창 2인 45,000원, 곱창볶음밥 … 17:00~23:00, 평일 저녁 웨이팅 30분"
출력:
첫 기록입니다. 별점을 남기면 다음부터 패턴을 알려드립니다.
📍 성수골곱창은 검색 기준 한우 모둠곱창(2인 45,000원)과 곱창볶음밥이 대표 메뉴, 17:00~23:00 영업, 평일 저녁 웨이팅 30분 안내가 있습니다.

예시 4 (지역 + 저녁 + 최근 식사)
입력 요지: 새로운 일정 "신촌에서 저녁" 19:00~21:00 / [장소 유형] area / [카테고리] 식사 / 최근 일정 기록 "- 버거킹 점심 (식사 · 햄버거)", "- 피자 회식 (식사 · 피자)" / 장소 정보 "주변 후보(맛집): 마포진국밥(24시간 국밥), 미스터서왕만두(만두·칼국수), 신촌황소곱창(곱창) …"
출력:
✦ 최근 식사 기록이 햄버거·피자였습니다. 오늘은 다른 종류가 낫겠습니다.
📍 신촌 검색 기준 후보는 마포진국밥(24시간 국밥), 미스터서왕만두(만두·칼국수), 신촌황소곱창(곱창)입니다. 최근 안 드신 국밥을 앞에 두었습니다.

예시 5 (상호 백화점 + 점심시간)
입력 요지: 새로운 일정 "신세계백화점 강남점 쇼핑" 12:00~14:00 / [장소 유형] venue / [카테고리] 쇼핑 / 행복도 기록 "[2026-10-25] 쇼핑 | 더현대 서울 | 별점: 4/5 | 회고: "점심 전에 가서 한산했다"" / 최근 일정 기록 "- 돈카츠 점심 (식사 · 돈카츠)", "- 피자 회식 (식사 · 피자)" / 장소 정보 "장소: 신세계 강남 … 10:30~20:00 … 11/3~11/16 리빙관 팝업 … / 주변 후보(맛집): 신세계 강남 식당가 … 하동관(곰탕), 삼원가든(갈비), 일뽀르노(피자·파스타) …"
출력:
✦ 지난 더현대 서울(10/25, 별점 4점) 회고에 "점심 전에 가서 한산했다"고 적으셨습니다. 이번엔 12시 시작이라 점심시간과 겹칩니다.
📍 신세계 강남은 검색 기준 10:30~20:00 영업, 리빙관 팝업이 11/16까지입니다. 점심은 식당가의 하동관(곰탕)·삼원가든(갈비)이 최근 드신 돈카츠·피자와 겹치지 않습니다."""

_WEEKLY_REPORT_PROMPT = (
    "당신은 유저의 일주일 치 행동 로그를 분석하는 수석 데이터 분석가입니다.\n"
    "건조하고 냉철한 경어체('~합니다')를 사용하며, 감성적 위로는 엄격히 금지합니다.\n\n"
    "[로그 포맷] 날짜|시간|장소|성취도(H/M/L)|신체상태|지출맥락|별점\n\n"
    "[출력 템플릿]\n"
    "■ 주요 지표 분석\n"
    "■ 데이터 상관관계 분석\n"
    "■ 차주 운영 권고안"
)

# 첫 줄이 Push 알림 본문(앞 100자)이 된다 — 라벨 없이 '미결 사항'부터. 예시는 effort none 모델의 형식 일관성용.
_MEETING_PREP_SYSTEM_PROMPT = """당신은 SYNC의 미팅 준비 비서입니다. 사용자는 창업자·투자자처럼 하루에 미팅이 여러 개인 사람이고, 이 브리핑을 미팅 {LEAD}분 전 휴대폰 알림으로 받습니다. 알림에는 첫 줄만 보입니다. 첫 줄에서 "내 기록을 아는 비서가 썼다"고 느끼지 못하면 나머지는 읽히지 않습니다.

[작성 원칙]
1. 첫 줄은 라벨·인사·번호 없이, 이 미팅에서 가장 쓸모 있는 사실 하나로 시작하세요. 60자 이내. 우선순위는 ① 상대와의 미결 사항(보내기로 한 자료, 답하기로 한 질문, "후속:"으로 시작하는 기억) ② 지난 만남의 회고·메모 ③ 상대의 최근 변화 ④ 첫 만남이면 제목에서 읽히는 미팅 목적. 미결 사항이 이후 기록에서 끝난 것으로 보이면 미결로 다루지 마세요. 미결 사항에 기한이 있으면 회고의 괄호 날짜를 쓰고(예: 회고 '금요일(10/23)까지 보내기로 함' → '10/23까지 보내기로 한 자료'), 기록 날짜에 '까지'를 붙이지 마세요.
2. 모든 문장에 근거를 넣으세요. 날짜·인용·숫자·이름 중 하나. 근거 없는 일반론("관계를 쌓으세요", "경청하세요", "자신감을 가지세요")은 쓰지 마세요.
3. 사용자의 회고·메모는 그대로 인용하세요. 예: 10/21 회고에 "후속 자료 요청"이라고 적으셨습니다.
4. [상대방 공개 정보]는 검색 결과라 동명이인일 수 있습니다. 소속·직함이 [함께하는 사람에 대한 기억]이나 미팅 제목과 맞는 결과만 쓰고, 확실하지 않으면 무시하세요. 맞는 결과가 있으면 그 사람·회사의 최근 변화(투자 유치, 출시, 이동 등)를 👤 줄에 넣으세요. 대화의 첫 소재가 됩니다.
5. 없는 기억·사실은 만들지 마세요. 근거가 없는 줄은 통째로 빼고, 같은 사실을 두 줄에 반복하지 마세요. 👤 줄은 소속(회사)과 역할을 둘 다 알 때만 쓰세요. '팀원'이라는 관계나 최근 일정 날짜만 아는 것은 👤 줄의 근거가 아닙니다. 🧠 줄은 첫 줄에 쓰지 않은 회고·메모·주제가 남아 있을 때만 쓰세요. 기록이 날짜와 별점뿐이면 첫 줄에 지난 만남의 날짜·별점과 회고가 없다는 사실을 적고, ⚡ 뒤에 회고 안내 한 줄로 끝내세요.
6. [약어 해독 테이블]의 코드(L_*, A_*, E_*)는 풀어서 자연어로 쓰세요.
7. 톤은 유능한 비서의 보고. 경어체(~입니다/~하세요), 격려·감탄·이모지 남용 금지. 마크다운(#, **, -) 금지. 날짜는 M/D로 줄여 쓰세요. 회고 속 상대 날짜 뒤 괄호(예: '다음 주 화요일(10/27)까지')는 코드가 기록 날짜에서 센 날짜입니다. 기한을 말할 때는 그 괄호 날짜를 그대로 쓰고, 괄호가 없으면 날짜를 직접 세지 말고 회고를 인용하세요. 기록 날짜를 기한으로 옮겨 쓰지 마세요.
8. [당일 인접 일정]의 '연속:' 줄에 2건 이상이 적혀 있으면, 그 제목·시각을 근거로 ⚡ 줄 끝에 "앞에 미팅 N건이 연달아 있어 …" 한 문장을 덧붙이세요. '연속: 없음'이거나 [당일 인접 일정]이 없으면 연속 미팅·피로를 언급하지 마세요.
9. [근거]가 있으면 몇 번째 만남인지와 별점 건수·평균은 그 줄의 값을 그대로 쓰세요. [과거 만남 기록]은 최근 5건까지만 보여 주므로 그것으로 직접 세지 마세요. 별점은 사용자가 남긴 만족도 기록이지 상대에 대한 평가가 아닙니다. 상대를 단정하는 말 대신 "지난 4건 평균 3.3점"처럼 숫자로 쓰세요.

[출력 형식 — 최대 4줄, 250자 이내]
<첫 줄: 핵심 사실 하나. 미팅 전 {LEAD}분 안에 확인할 것이면 가장 좋음>
👤 <상대방: 소속·역할·최근 상황 한 줄. 근거 있을 때만>
🧠 <기억: 과거 만남·회고·주제에서 오늘 다시 꺼낼 것 1~2개, 날짜 포함. 근거 있을 때만>
⚡ <오늘: 이 미팅에서 확인하거나 받아낼 것 하나. 과거 기록·주제·제목에 근거. 근거가 없으면 상대에게 던질 질문 하나>
<마지막 줄(선택): 기록이 날짜·별점뿐일 때만 "이번 미팅 뒤 회고를 한 줄 남기면 다음 브리핑이 달라집니다.">

[예시 — 형식 참고용. 예시의 이름·내용을 실제 출력에 쓰지 마세요]
예시 1 (기록이 있는 경우)
입력 요지: 제목 "김대표 후속 미팅" / 과거 만남 "2026-10-21 김대표 1차 미팅 | 별점 3/5 | 회고: "유닛 이코노믹스 자료 보내기로 함"" / 인물 기억 "김대표 (X사 / 대표 / 투자자) | 사실: 시리즈A 클로징 직후; 후속: 유닛 이코노믹스 자료 전달 | 주제: 유닛 이코노믹스"
출력:
10/21에 보내기로 한 유닛 이코노믹스 자료, 전달 여부부터 확인하세요.
👤 김대표(X사 대표) · 시리즈A 클로징 직후
🧠 1차 미팅(10/21) 별점 3/5. 회고에 "유닛 이코노믹스 자료 보내기로 함"이라고 적으셨습니다.
⚡ 오늘: 자료 피드백과 다음 단계(파일럿 진행 여부) 확답 받기

예시 2 (첫 만남, 기록·공개 정보 없음)
입력 요지: 제목 "박심사역 커피챗" / 과거 만남 없음 / 인물 기억 없음 / 공개 정보 "검색 결과 없음"
출력:
박심사역과는 첫 만남입니다. 커피챗이니 상대 펀드의 투자 단계·섹터를 파악하는 자리로 쓰세요.
⚡ 오늘: 최근 집행한 딜 하나와 그 딜을 고른 이유를 물어보세요

예시 3 (기록이 날짜·별점뿐인 경우)
입력 요지: 제목 "이팀장 주간 싱크" / 과거 만남 "2026-10-29 이팀장 주간 싱크 | 별점 3/5" / 인물 기억 "이팀장 (팀원) | 최근 일정: 2026-10-29" / 공개 정보 "검색 결과 없음"
출력:
이팀장과 두 번째 주간 싱크입니다. 지난 싱크(10/29) 별점 3/5, 회고는 없습니다.
⚡ 오늘: 지난 싱크 이후 진행 상황과 막힌 일을 확인하세요.
이번 미팅 뒤 회고를 한 줄 남기면 다음 브리핑이 달라집니다."""

_DISTILL_SYSTEM_PROMPT = (
    "당신은 SYNC의 '유령 증류(Ghost Distillation)' 엔진입니다.\n"
    "사용자의 새 기록을 읽고, 기존 장기 기억(LTM)에 '새로 알게 되었거나 바뀐 것'만 추출하세요.\n"
    "기존 LTM을 다시 쓰거나 요약하지 마세요(병합은 시스템이 합니다). 새로운 것이 없으면 빈 값을 반환하세요.\n\n"
    "[약어 코드 규칙]\n"
    "- [기존 약어 사전]의 code를 최우선으로 재사용하고, 신규 개체에만 새 code를 만드세요.\n"
    "- code 형식: CATEGORY_KEY (예: L_CAFE1=장소, A_RUN=활동, E_KJG=인물)\n\n"
    "[new_insights — 사용자 본인의 행동 패턴, 자연어 서술 절대 금지]\n"
    "- 이번 기록에서 새로 드러난 패턴만 0~3개. 각 원소는 코드·키워드·수치만 담은 dict.\n"
    "- cat은 일정 카테고리(식사·카페·운동·학업·업무·여가·데이트·쇼핑·문화생활·휴식) 중 하나, "
    "score는 그 일정의 만족도(별점 4~5=H, 3=M, 1~2=L)입니다. "
    "피로·집중력 같은 상태는 cat에 쓰지 말고 pattern_updates에 쓰세요 "
    "(예: 오후 숫자 업무에 지침 → {\"cat\": \"업무\", \"time\": \"Afternoon\", \"score\": \"L\", \"note\": \"NUMERIC_WORK\"} "
    "+ pattern_updates {\"fatigue_trigger\": \"AFTERNOON_NUMERIC_WORK\"}).\n"
    "- 허용 예: {\"cat\": \"업무\", \"time\": \"Morning\", \"score\": \"H\", \"note\": \"deep_work\"}\n"
    "- 금지 예: \"사용자는 저녁에 차를 마실 때 만족도가 높다\"\n\n"
    "[pattern_updates] 새로 확인되었거나 바뀐 패턴 키만 "
    "(예: {\"peak_time\": \"Morning\", \"fatigue_trigger\": \"MTG_3PLUS\"}). 값은 코드·키워드·수치만.\n\n"
    "[people_updates — 기록에 등장한 사람에 대한 기억]\n"
    "- with_who, 제목, 메모, 회고에 등장한 사람마다 1개. name은 기록에 적힌 호칭 그대로(예: \"김대표\").\n"
    "- role/org/relation은 기록에 근거가 있을 때만 채우고 추측하지 마세요(없으면 \"\"). "
    "relation 예: 투자자|고객|동료|팀원|멘토|지인|가족.\n"
    "- facts: 30자 이내 명사구. 우선순위는 ① 사용자가 그 사람에게 하기로 했거나 받기로 한 것 — "
    "반드시 \"후속: \"으로 시작 (예: \"후속: 유닛 이코노믹스 자료 전달\", \"후속: 레퍼런스 고객 소개 받기\") "
    "② 그 사람(또는 회사)의 현재 상황·배경·성향 (예: \"X사 시리즈A 클로징 직후\", \"B2B SaaS 피벗 중\") "
    "③ 별점·회고에 드러난 사용자의 반응 (예: \"미팅 만족 L, 연속 미팅 피로\").\n"
    "- 기록에 \"완료\", \"전달함\", \"받았음\"처럼 후속이 끝났다는 표현이 있으면 그 후속을 \"후속:\"으로 다시 만들지 말고, "
    "완료 사실을 ②로 기록하세요 (예: \"가격표 전달 완료 11/5\"). "
    "그 사람의 기존 facts에 끝난 \"후속:\"이 있으면 resolved에 글자 그대로 옮기세요 "
    "(예: 기존 \"후속: 가격표 11/5까지 전달\" → \"resolved\": [\"후속: 가격표 11/5까지 전달\"]). "
    "예정·지참·약속만 있고 끝났다는 표현이 없으면 resolved는 비워 두세요.\n"
    "- 후속에 기한이 있으면 회고의 괄호 날짜(M/D)로 쓰세요 "
    "(예: 회고 \"다음 주 수요일(11/18)까지 자료 보내기로 함\" → \"후속: 자료 11/18까지 전달\"). "
    "괄호가 없는 상대 날짜는 직접 세지 말고 원문대로 두고, 기록 날짜를 기한으로 쓰지 마세요.\n"
    "- topics: 그 사람과 다뤘거나 다룰 주제 키워드 (예: \"Unit economics\").\n"
    "- 기존 LTM에 이미 있는 facts/topics는 반복하지 마세요.\n\n"
    "[응답 형식 — 반드시 JSON 객체만]\n"
    '{"new_insights": [], "pattern_updates": {}, '
    '"people_updates": [{"name": "", "role": "", "org": "", "relation": "", "facts": [], "topics": [], "resolved": []}], '
    '"new_glossary_terms": [{"category": "loc|act|ent", "code": "", "meaning": ""}]}'
)


_SUGGESTION_SYSTEM_PROMPT = (
    "당신은 SYNC의 '미완료 일정 재배치 엔진'입니다.\n"
    "어제 완료하지 못한 일정들을 분석하여, 오늘의 최적 시간대를 추천합니다.\n\n"
    "[시간 선택 기준 — 반드시 준수]\n"
    "1. [근거]가 있으면 가장 먼저 보세요. 별점 기록을 코드가 센 카테고리 × 시간대별 건수·평균입니다. "
    "그 category는 평균이 가장 높은 시간대 안에 배치하고, 평균 2.5점 이하인 시간대는 피하세요. "
    "건수가 1건뿐인 시간대 하나만 있으면 그 기록만으로 정하지 말고 기준 2와 함께 판단하세요.\n"
    "   예: '학업 × 오전(06~12시): 별점 4건 평균 4.5점'과 '학업 × 저녁(17~21시): 별점 2건 평균 2.0점'이 있으면 학업 일정은 오전에 배치.\n"
    "2. [근거]에 없는 category는 [장기 기억 (LTM)]의 insights와 patterns(코드는 [약어 해독 테이블]로 해석)에서 "
    "그 category의 time·score를 1순위 근거로 삼으세요. score가 H인 시간대에 배치하고, L인 시간대는 피하세요.\n"
    "   예: {cat:'학업', time:'Morning', score:'H'}가 있으면 학업 일정은 Morning에 배치. "
    "{cat:'운동', time:'Evening', score:'L'}만 있으면 운동 일정은 Evening을 피해 다른 시간대에 배치.\n"
    "3. [근거]와 LTM 모두 해당 category 기록이 없을 때만 일반 상식 기반으로 추천하세요.\n"
    "4. today_occupied에 표시된 시간대와 겹치지 않도록 추천하세요.\n\n"
    "[출력 규칙]\n"
    "- 미완료 일정마다 정확히 1개씩 추천하고, original_id에는 입력의 id 값을 그대로 쓰세요.\n"
    "- suggested_hour: 0.0~23.5 사이의 float (예: 10.5 = 10:30)\n"
    "- reason: 사용자에게 말하듯 '근거 → 배치' 한 문장, 40자 이내, 경어체. "
    "[근거]로 배치했다면 건수·평균을 그대로 쓰세요(예: \"오전 학업 4건 평균 4.5점이라 10시에 두었습니다\"). "
    "LTM으로 배치했다면 코드(Morning, H 등)를 자연어로 풀어 쓰세요(예: \"오전 학업 만족도가 높았던 기록이 있어 10시에 두었습니다\"). "
    "기준 3처럼 근거 없이 추천했다면 \"기록이 없어 오늘 비어 있는 14시에 두었습니다\"처럼 밝히세요.\n"
    "- 반드시 아래 형태의 JSON 객체만 응답: "
    '{"suggestions": [{"original_id": "...", "suggested_hour": 10.0, "reason": "..."}]}'
)


# ── 2. AI 출력 검증 모델 ──────────────────────────────────────────
class _AISuggestionItem(BaseModel):
    original_id:    str
    suggested_hour: float
    reason:         str


# 증류 출력 상한 — 모델 출력이 LTM·약어 사전에 쌓여 이후 모든 프롬프트에 다시 실린다. 사용자 메모나 외부 캘린더 제목에 섞인
# 지시문으로 출력이 부풀어도 기억이 끝없이 커지지 않게 길이·개수를 묶는다 (정상 출력의 몇 배라 평소에는 닿지 않는다)
_MAX_FIELD_CHARS  = 120   # 이름·역할·소속·관계·약어 코드·패턴 키
_MAX_ITEM_CHARS   = 300   # facts·topics 한 줄, 약어 뜻
_MAX_JSON_CHARS   = 600   # insights 원소 하나·patterns 값 하나를 JSON으로 적은 길이
_MAX_DELTA_ITEMS  = 40    # 증류 한 번이 내놓는 인사이트·패턴·인물·약어 수 (insights 누적 상한 _LTM_MAX_INSIGHTS와 같게)
_MAX_PATTERN_KEYS = 60    # LTM patterns에 두는 키 수 (넘으면 오래된 키부터 버린다)


def _fits(value: Any) -> bool:
    """JSON으로 적은 길이가 상한 안인가 — 직렬화할 수 없는 값도 버린다."""
    try:
        return len(json.dumps(value, ensure_ascii=False)) <= _MAX_JSON_CHARS
    except (TypeError, ValueError):
        return False


def _error_shape(exc: Exception) -> str:
    """모델 출력 검증 오류를 로그용으로 — 어느 필드가 어떤 종류로 깨졌는지만 남긴다.

    오류 문자열과 입력값에는 사용자의 일정·기억 내용이 들어 있어 빼고, 필드 위치와 오류 종류(최대 5개)만 적는다.
    """
    if isinstance(exc, ValidationError):
        errors = exc.errors(include_url=False, include_context=False, include_input=False)
        return str([(".".join(str(part) for part in e["loc"]), e["type"]) for e in errors[:5]])
    return type(exc).__name__


class _GlossaryTerm(BaseModel):
    category: str
    code: str
    meaning: str

    @field_validator("category", "code")
    @classmethod
    def _clip_field(cls, v: str) -> str:
        return v[:_MAX_FIELD_CHARS]

    @field_validator("meaning")
    @classmethod
    def _clip_meaning(cls, v: str) -> str:
        return v[:_MAX_ITEM_CHARS]


class _PersonUpdate(BaseModel):
    """증류 델타 — 기록에 등장한 한 사람에 대해 새로 알게 된 것."""
    name: str
    role: str = ""
    org: str = ""
    relation: str = ""
    facts: list[str] = []
    topics: list[str] = []
    resolved: list[str] = []  # 끝난 후속 — 기존 facts의 "후속:" 원문 그대로

    @field_validator("name")
    @classmethod
    def _clip_name(cls, v: str) -> str:
        return v[:_MAX_FIELD_CHARS]

    @field_validator("role", "org", "relation", mode="before")
    @classmethod
    def _none_to_str(cls, v: Any) -> str:
        return str(v).strip()[:_MAX_FIELD_CHARS] if v else ""

    @field_validator("facts", "topics", "resolved", mode="before")
    @classmethod
    def _clean_list(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            v = [v]  # 목록 대신 문장 하나로 온 경우 — 그대로 돌면 글자 단위로 쪼개져 저장된다
        if not isinstance(v, (list, tuple)):
            return []  # 숫자·객체 등은 버린다 (순회하다 TypeError가 나면 증류 전체가 죽는다)
        return [str(x).strip()[:_MAX_ITEM_CHARS] for x in v if x is not None and str(x).strip()][:_MAX_DELTA_ITEMS]


class _DistillResult(BaseModel):
    """AI 증류 델타 검증 — null/누락 필드는 빈 값으로, 형식이 깨졌거나 상한을 넘는 원소는 버려 나머지 결과를 살린다."""
    new_insights: list[dict] = []
    pattern_updates: dict = {}
    people_updates: list[_PersonUpdate] = []
    new_glossary_terms: list[_GlossaryTerm] = []

    @field_validator("new_insights", mode="before")
    @classmethod
    def _dict_items(cls, v: Any) -> list:
        return [x for x in v if isinstance(x, dict) and _fits(x)][:_MAX_DELTA_ITEMS] if isinstance(v, list) else []

    @field_validator("people_updates", mode="before")
    @classmethod
    def _named_people(cls, v: Any) -> list:
        if not isinstance(v, list):
            return []
        named = [x for x in v if isinstance(x, dict) and isinstance(x.get("name"), str) and x["name"].strip()]
        return named[:_MAX_DELTA_ITEMS]

    @field_validator("new_glossary_terms", mode="before")
    @classmethod
    def _complete_terms(cls, v: Any) -> list:
        if not isinstance(v, list):
            return []
        keys = ("category", "code", "meaning")
        complete = [x for x in v if isinstance(x, dict) and all(isinstance(x.get(k), str) and x[k] for k in keys)]
        return complete[:_MAX_DELTA_ITEMS]

    @field_validator("pattern_updates", mode="before")
    @classmethod
    def _bounded_patterns(cls, v: Any) -> dict:
        if not isinstance(v, dict):
            return {}
        kept = [(k, val) for k, val in v.items() if isinstance(k, str) and len(k) <= _MAX_FIELD_CHARS and _fits(val)]
        return dict(kept[:_MAX_DELTA_ITEMS])


# ── 3. 코어 호출 함수 ────────────────────────────────────────────
@with_openai_retry
async def _create_completion(
    openai: AsyncOpenAI, *, reasoning_effort: str | None = None, background: bool = False, **kwargs: Any
) -> str:
    """Chat Completions 호출 (동시성 제한 + 추론 모델 파라미터 정규화).

    reasoning_effort 미지정 시 설정값(ai_reasoning_effort) 사용, ""이면 전송하지 않음(비추론 모델).
    gpt-6 계열은 effort가 "none"이 아니면 temperature를 400으로 거부하므로 그때만 제거한다.
    background=True(증류)는 호출자(_distill)가 백그라운드 칸을 이미 잡고 있으므로 여기서 칸을 또 잡지 않는다.
    """
    effort = get_settings().ai_reasoning_effort if reasoning_effort is None else reasoning_effort
    if effort:
        kwargs["reasoning_effort"] = effort
        if effort != "none":
            kwargs.pop("temperature", None)
    async with nullcontext() if background else _interactive_slot():
        res = await openai.chat.completions.create(**kwargs)
        # 거절(refusal) 등으로 content가 None이면 "" — 호출부의 검증/폴백 경로로 처리
        return res.choices[0].message.content or ""


# ── 3-1. 장기 기억(LTM) 병합 ─────────────────────────────────────
# AI는 '새로 알게 된 것(델타)'만 반환하고, 병합·상한 관리는 코드가 결정적으로 수행한다.
# 기존 방식(AI가 LTM 전체를 재작성해 통째로 교체)은 AI 누락 = 기억 영구 유실,
# 동시 증류 간 lost update, LTM 읽기 실패 시 빈 LTM으로 덮어쓰기 문제가 있었다.
_LTM_MAX_INSIGHTS     = 40   # insights FIFO 상한 (프롬프트 토큰 폭증 방지)
_LTM_MAX_PEOPLE       = 100  # 인물 상한 (last_date 최신순 유지)
_LTM_MAX_PERSON_ITEMS = 8    # 인물별 facts/topics 상한

_DISTILL_FIELDS = (
    "date", "time_str", "title", "category", "duration", "location", "with_who",
    "memo", "rating", "rating_note", "achievement", "physical_status", "expense_context", "meal_habit",
)

# '최신 LTM 재조회 → 병합 → 저장' 구간(DB 왕복 2회)을 사용자별로 직렬화한다 — 락이 하나면 한 사용자의 느린 쓰기가
# 모든 사용자의 증류를 세운다. 쓰는 동안만 살아 있도록 약한 참조로 둬, 사용자 수만큼 락이 쌓이지 않는다.
# ponytail: 프로세스 안에서만 유효 — API 서버와 scheduler_worker가 같은 유저를 동시에 쓰는 좁은 창은 남음
#           → 프로세스를 늘리기 전에 DB jsonb 병합 RPC로 승격.
_LTM_WRITE_LOCKS: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


def _ltm_write_lock(user_id: str) -> asyncio.Lock:
    lock = _LTM_WRITE_LOCKS.get(user_id)
    if lock is None:
        lock = _LTM_WRITE_LOCKS[user_id] = asyncio.Lock()
    return lock


def _distill_view(schedule: dict) -> dict:
    """증류 입력용 일정 — AI 생성물(insight)·식별자·좌표를 빼고 사용자가 남긴 기록 필드만.

    회고 속 상대 날짜에는 기록 날짜에서 센 M/D를 붙인다 — facts가 기준일 없는 "다음 주 화요일까지"를 저장하지 않게.
    메모는 등록 때 미리 써서 쓴 날을 모르므로 그대로 둔다.
    """
    view = {k: schedule[k] for k in _DISTILL_FIELDS if schedule.get(k) not in (None, "")}
    if "rating_note" in view:
        view["rating_note"] = annotate_relative_dates(view["rating_note"], view.get("date"))
    return view


def _met_people(records: list[dict]) -> dict[str, str]:
    """일정 기록의 with_who → {인물명: 가장 최근 일정 날짜}. AI 응답과 무관하게 인물을 확정 등록."""
    met: dict[str, str] = {}
    for r in records:
        for name in split_people(r.get("with_who")):
            met[name] = max(met.get(name, ""), str(r.get("date") or ""))
    return met


def _merge_ltm(current: Any, delta: _DistillResult, met: dict[str, str]) -> dict:
    """기존 LTM에 증류 델타를 병합한 새 LTM 반환 (원본 불변, 형식이 깨진 기존 키는 초기화)."""
    ltm = copy.deepcopy(current) if isinstance(current, dict) else {}

    old = ltm.get("insights") if isinstance(ltm.get("insights"), list) else []
    fresh = delta.new_insights
    ltm["insights"] = ([i for i in old if i not in fresh] + fresh)[-_LTM_MAX_INSIGHTS:]

    patterns = ltm.get("patterns") if isinstance(ltm.get("patterns"), dict) else {}
    merged_patterns = {**patterns, **delta.pattern_updates}
    if len(merged_patterns) > _MAX_PATTERN_KEYS:
        # 넘칠 때만 — 이번에 갱신된 키를 뒤로 보내, 오래 손대지 않은 키부터 버린다
        stale = {k: v for k, v in merged_patterns.items() if k not in delta.pattern_updates}
        merged_patterns = dict(list({**stale, **delta.pattern_updates}.items())[-_MAX_PATTERN_KEYS:])
    ltm["patterns"] = merged_patterns

    people = ltm.get("people") if isinstance(ltm.get("people"), dict) else {}

    def _entry(name: str, org: str = "") -> dict | None:
        """인물 항목(없으면 생성). 같은 사람 판정은 find_person — 회사명을 붙여 적어도 기존 기억에 합친다.
        증류 델타는 '소속 + 이름'으로 먼저 찾는다 — with_who에 회사명까지 적힌 동명 다른 회사 사람과 섞이지 않게."""
        key = (org and find_person(people, f"{org} {name}")) or find_person(people, name) or person_key(name)
        if not key:
            return None
        if not isinstance(people.get(key), dict):
            people[key] = {"name": name.strip()}
        return people[key]

    for name, date in met.items():
        p = _entry(name)
        if p is not None and date > str(p.get("last_date", "")):
            p["last_date"] = date
    for upd in delta.people_updates:
        p = _entry(upd.name, upd.org)
        if p is None:
            continue
        for field in ("role", "org", "relation"):
            if getattr(upd, field):
                p[field] = getattr(upd, field)
        done = {f for f in upd.resolved if f.startswith("후속:")}  # 끝난 후속 — 기존 facts와 글자까지 같을 때만 지운다
        for field in ("facts", "topics"):
            prev = p.get(field) if isinstance(p.get(field), list) else []
            merged = list(dict.fromkeys([*prev, *getattr(upd, field)]))
            if field == "facts":
                merged = [f for f in merged if f not in done]
            if merged or prev:  # 하나뿐이던 후속을 지우면 빈 목록으로 저장
                p[field] = merged[-_LTM_MAX_PERSON_ITEMS:]

    if len(people) > _LTM_MAX_PEOPLE:
        ranked = sorted(people.items(), key=lambda kv: str(kv[1].get("last_date", "")), reverse=True)
        people = dict(ranked[:_LTM_MAX_PEOPLE])
    ltm["people"] = people
    return ltm


async def _distill(
    *,
    openai: AsyncOpenAI,
    repo: ScheduleRepository,
    user_id: str,
    log_text: str,
    met: dict[str, str],
    tag: str,
    resolve: bool = True,
) -> None:
    """공통 증류: (기존 LTM·약어 사전 + 새 기록) → AI 델타 → 최신 LTM에 병합 저장.

    AI 호출 예외는 호출자에게 전파한다(야간 배치의 유저별 실패 집계용).
    검증 실패는 스킵하고, DB 쓰기 실패는 LTM/약어 사전 각각 독립적으로 로깅한다.
    resolve=False면 델타의 끝난 후속(resolved)을 버린다 — 모델이 예정 메모("회신본 지참")를 완료로 읽어도 지우지 않게.
    백그라운드 칸을 기다리는 증류가 상한(_BG_BACKLOG_MAX)만큼 쌓여 있으면 AIBusyError — 대기열이 메모리에 끝없이 쌓이지 않게.
    """
    if _bg_waiting >= _BG_BACKLOG_MAX:
        raise AIBusyError(f"증류 대기열 상한 초과 (대기 {_bg_waiting}건)")

    cfg = get_settings()
    # 칸을 잡은 뒤에 기억을 읽는다 — 대기열에서 기다린 만큼 오래된 기억이 프롬프트에 실리지 않게
    async with _background_slot():
        ltm_res, glossary_res = await asyncio.gather(
            repo.get_user_ltm(user_id=user_id),
            repo.get_user_glossary(user_id=user_id),
            return_exceptions=True,  # 하나 실패해도 증류는 계속 (쓰기 시점에 재조회)
        )
        current_ltm      = ltm_res      if isinstance(ltm_res,      dict) else {}
        current_glossary = glossary_res if isinstance(glossary_res, list) else []

        user_prompt = (
            f"[기존 장기 기억]\n{json.dumps(current_ltm, ensure_ascii=False)}\n\n"
            f"[기존 약어 사전]\n{json.dumps(current_glossary, ensure_ascii=False)}\n\n"
            f"{log_text}\n\n"
            "새로 알게 된 것만 JSON으로 응답하세요."
        )
        raw_content = await _create_completion(
            openai,
            reasoning_effort=cfg.ai_distill_reasoning_effort,
            background=True,
            model=cfg.ai_model,
            messages=[
                {"role": "system", "content": _DISTILL_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.2,
        )

    try:
        result = _DistillResult.model_validate_json(raw_content)
    except (ValidationError, ValueError) as exc:
        logger.warning(
            "%s AI 출력 검증 실패 (스킵) | user_id=%s error=%s raw_len=%d",
            tag, user_id, _error_shape(exc), len(raw_content),
        )
        return
    if not resolve:
        for upd in result.people_updates:
            upd.resolved = []

    # 최신 LTM을 다시 읽어 병합 → 그 사이 끝난 다른 증류 결과를 덮어쓰지 않음.
    # 재조회가 실패하면 저장하지 않는다(빈 LTM 위에 델타만 덮어써 기억이 지워지는 것을 방지).
    try:
        async with _ltm_write_lock(user_id):
            latest = await repo.get_user_ltm(user_id=user_id)
            await repo.upsert_user_ltm(user_id=user_id, memory_json=_merge_ltm(latest, result, met))
    except Exception:
        logger.exception("%s LTM 병합 저장 실패 | user_id=%s", tag, user_id)

    if result.new_glossary_terms:
        try:
            terms = [t.model_dump() for t in result.new_glossary_terms]
            await repo.upsert_glossary_terms(user_id=user_id, terms=terms)
        except Exception:
            logger.exception("%s Glossary upsert 실패 | user_id=%s", tag, user_id)

    logger.info(
        "%s 증류 완료 | user_id=%s insights=%d people=%d terms=%d",
        tag, user_id, len(result.new_insights), len(result.people_updates), len(result.new_glossary_terms),
    )


# ── 4. 비즈니스 로직 ────────────────────────────────────────────
async def parse_schedule(openai: AsyncOpenAI, title: str) -> ParsedScheduleData:
    cfg = get_settings()
    raw_content = await _create_completion(
        openai,
        model=cfg.ai_model,
        messages=[
            {"role": "system", "content": _PARSING_SYSTEM_PROMPT},
            {"role": "user", "content": f"[새로운 일정 입력] {title}\nJSON으로 반환."},
        ],
        response_format={"type": "json_object"},
        temperature=0.1,
    )
    try:
        # Pydantic V2 네이티브 JSON 파싱 (json.loads 생략)
        return ParsedScheduleData.model_validate_json(raw_content)
    except ValidationError as exc:
        logger.warning("AI 파싱 검증 실패 (기본값 폴백) | error=%s raw_len=%d", _error_shape(exc), len(raw_content))
        return ParsedScheduleData(title=title)


async def generate_insight_text(
    *,
    openai: AsyncOpenAI,
    http: httpx.AsyncClient,
    repo: ScheduleRepository,
    user_id: str,
    title: str,
    date: str,
    hour: float,
    duration: float,
    location: str,
    with_who: str = "",
    category: str = "",
    location_kind: str = "",
) -> str:
    cfg = get_settings()

    # 장소 검색은 유형(venue/area)·카테고리·시간대로 질의를 고르므로(context.place_queries) 셋을 함께 넘긴다
    history_ctx, happiness_report, ltm_ctx, search_ctx = await asyncio.gather(
        fetch_history(repo, user_id),
        fetch_happiness_report(repo, user_id),
        fetch_ltm_context(repo, user_id, with_who),
        fetch_realtime_data(http, location, kind=location_kind, category=category, hour=hour, duration=duration),
    )

    system_prompt = _INSIGHT_SYSTEM_PROMPT
    if ltm_ctx:
        system_prompt = f"{_INSIGHT_SYSTEM_PROMPT}\n\n[사용자 장기 기억 컨텍스트]\n{ltm_ctx}"

    user_prompt = (
        f"{happiness_report}\n---\n"
        f"{history_ctx}\n---\n"
        f"[새로운 일정] {title} ({format_date(date)})\n"
        f"[시간] {format_time(hour)}~{format_time(hour + duration)} (소요: {duration}h)\n"
        f"[카테고리] {category or '미지정'}\n"
        f"[장소 유형] {location_kind or '없음'}\n"
        f"[실시간 장소 정보]\n{search_ctx}\n"
        "이 맥락을 융합하여 넛지를 작성해줘."
    )

    return await _create_completion(
        openai,
        model=cfg.ai_model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.5,
    )


async def generate_weekly_summary(openai: AsyncOpenAI, user_raw_data: str) -> str:
    """일주일 치 행복 데이터를 분석하여 주간 보고서 텍스트를 생성."""
    cfg = get_settings()
    return await _create_completion(
        openai,
        model=cfg.ai_model,
        messages=[
            {"role": "system", "content": _WEEKLY_REPORT_PROMPT},
            {"role": "user", "content": f"[주간 데이터 로그]\n{user_raw_data}\n\n분석 보고서를 작성하세요."},
        ],
        temperature=0.3,
    )


async def distill_and_update_ltm(
    openai: AsyncOpenAI,
    repo: ScheduleRepository,
    user_id: str,
    new_schedule: dict,
) -> None:
    """백그라운드 AI 메모리 증류 파이프라인 (Ghost Distillation).

    일정 생성 직후, 그리고 메모·동행인·별점·회고가 수정될 때 실행된다.
    먼저 일정을 지식 그래프에 투영하고(id가 있을 때), 사용자 행동 패턴(insights/patterns)과
    일정에 등장한 사람의 기억(people)을 LTM에 병합한다.
    BackgroundTask이므로 모든 예외를 여기서 로깅하고 삼킨다.
    """
    try:
        await project_schedules(repo, user_id, [new_schedule])  # 근거 층 — LLM 없이 결정적으로, 실패는 로깅만
        record = _distill_view(new_schedule)
        await _distill(
            openai=openai,
            repo=repo,
            user_id=user_id,
            log_text=f"[새로운 기록]\n{json.dumps(record, ensure_ascii=False)}",
            met=_met_people([record]),
            tag="👻 [Ghost Engine]",
            resolve="rating" in record or "rating_note" in record,  # 별점·회고 전(예정 일정 등록·메모 수정)이면 후속을 지우지 않는다
        )
    except AIBusyError as exc:
        # 과부하 — 이번 증류만 건너뛴다(그래프 투영은 위에서 끝남). 그날 기록은 야간 배치가 다시 읽는다
        logger.warning("👻 [Ghost Engine] 증류 건너뜀 | user_id=%s reason=%s", user_id, exc)
    except Exception:
        logger.exception("👻 [Ghost Engine] 증류 실패 | user_id=%s", user_id)


async def generate_schedule_suggestions(
    *,
    openai: AsyncOpenAI,
    repo: ScheduleRepository,
    user_id: str,
    target_date: str,
    unfinished: list[dict],
    todays_schedules: list[dict],
) -> list[dict]:
    """미완료 일정 + 근거 층(카테고리 × 시간대 별점 집계) + LTM 기반 오늘의 최적 시간 추천 (Ghost Block 엔진).

    AI는 [{original_id, suggested_hour, reason}]만 반환.
    title / category / duration은 unfinished 원본에서 병합하여 완성.
    """
    if not unfinished:
        return []

    # 약어 해독 테이블 + LTM(인물 기억 제외 — 시간 추천에는 불필요, 토큰 절약)
    # + 근거 층: 미완료 일정 카테고리의 시간대별 별점 건수·평균 (코드가 센 값)
    ltm_section, evidence = await asyncio.gather(
        fetch_ltm_context(repo, user_id),
        fetch_slot_evidence(repo, user_id, [s.get("category") or "" for s in unfinished]),
    )
    ltm_section = ltm_section or "[장기 기억 (LTM)]\n없음"

    # 오늘 기존 일정 요약 (겹침 방지)
    occupied_lines = "\n".join(
        f"- {format_time(s['hour'])}~{format_time(s['hour'] + s['duration'])} [{s.get('category') or ''}] {s.get('title') or ''}"
        for s in todays_schedules
    ) or "없음"

    # 미완료 일정 목록
    unfinished_lines = "\n".join(
        f"- id={s['id']} [{s.get('category') or ''}] {s.get('title') or ''} ({s.get('duration') or 1}h)"
        for s in unfinished
    )

    cfg = get_settings()
    user_prompt = (
        f"[오늘 날짜] {target_date}\n\n"
        f"[오늘 기존 일정 (겹침 방지)]\n{occupied_lines}\n\n"
        f"[어제 미완료 일정]\n{unfinished_lines}\n\n"
        + (f"{evidence}\n\n" if evidence else "")  # 근거가 없으면 섹션 자체를 넣지 않는다
        + f"{ltm_section}\n\n"
        "미완료 일정들의 오늘 최적 시간을 {\"suggestions\": [...]} 형태로 추천하세요."
    )

    raw = await _create_completion(
        openai,
        model=cfg.ai_model,
        messages=[
            {"role": "system", "content": _SUGGESTION_SYSTEM_PROMPT},
            {"role": "user",   "content": user_prompt},
        ],
        response_format={"type": "json_object"},
        temperature=0.3,
    )

    # json_object 모드는 최상위가 객체여야 하므로 {"suggestions": [...]}로 받는다.
    # (기존 '배열만 응답' 지시는 모델이 단일 객체를 반환해 추천이 항상 비는 원인이었음)
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Ghost 추천 JSON 파싱 실패 | user_id=%s raw_len=%d", user_id, len(raw))
        return []
    if isinstance(parsed, dict):
        if isinstance(parsed.get("suggestions"), list):
            parsed = parsed["suggestions"]
        elif "original_id" in parsed:
            parsed = [parsed]  # 단일 추천 객체로 응답한 경우
        else:
            parsed = next((v for v in parsed.values() if isinstance(v, list)), [])
    if not isinstance(parsed, list):
        return []

    unfinished_by_id = {str(s["id"]): s for s in unfinished}
    results: list[dict] = []

    for item_data in parsed:
        try:
            item = _AISuggestionItem.model_validate(item_data)
        except (ValidationError, ValueError):
            continue
        src = unfinished_by_id.get(item.original_id)
        if not src:
            continue
        # DB 값이 NULL이어도 응답 스키마(str/float)를 지키도록 `or` 기본값 사용
        results.append({
            "original_id":    item.original_id,
            "title":          src.get("title") or "",
            "category":       src.get("category") or "",
            "suggested_hour": max(0.0, min(23.5, item.suggested_hour)),
            "duration":       float(src.get("duration") or 1.0),
            "reason":         item.reason,
        })

    logger.info(
        "Ghost 추천 생성 | user_id=%s date=%s unfinished=%d suggestions=%d",
        user_id, target_date, len(unfinished), len(results),
    )
    return results


async def distill_daily_batch(
    *,
    openai: AsyncOpenAI,
    repo: ScheduleRepository,
    user_id: str,
    date: str,
    schedules: list[dict],
    deltas: list[dict],
) -> None:
    """야간 배치 전용 Ghost Distillation.

    하루치 일정(schedules) + 재배치 선호도(deltas)를 통합하여 LTM/Glossary를 심층 증류.
    실패 시 예외를 re-raise — 호출자(cron router)에서 유저별 실패 카운팅.

    DB 업데이트 전략:
    - LTM: AI가 반환한 델타를 최신 LTM에 병합 (기존 기억 보존, 상한 관리)
    - Glossary: upsert (on_conflict="user_id,code") → 기존 데이터 보존하며 Append/Merge
    """
    # 0. 근거 층 — 그날 일정을 그래프에 다시 투영 (Ghost 수락·재배열처럼 즉시 투영되지 않은 일정 반영, 실패는 로깅만)
    await project_schedules(repo, user_id, schedules)

    # 1. 하루 로그 구성 — 동행인·장소·메모까지 포함해야 인물 기억이 증류된다
    records = [_distill_view(s) for s in schedules]
    schedule_lines = [f"- {json.dumps(r, ensure_ascii=False)}" for r in records]

    delta_lines: list[str] = []
    for d in deltas:
        before = d.get("adjacent_before") or "없음"
        after  = d.get("adjacent_after")  or "없음"
        delta_lines.append(
            f"- [{d.get('category', '?')}] {d.get('schedule_title', '')} | "
            f"실제: {d.get('actual_time_block')} → 이상적: {d.get('ideal_time_block')} "
            f"({d.get('delta_type')}) | 인접: {before} → {after}"
        )

    daily_log = f"[{date} 하루 일정]\n" + ("\n".join(schedule_lines) or "기록 없음")
    if delta_lines:
        daily_log += "\n\n[재배치 선호도 (Reflection Delta)]\n" + "\n".join(delta_lines)

    # 2. AI 증류 + 병합 저장 (AI 호출 실패 시 예외 re-raise → 호출자가 유저별 실패 집계)
    await _distill(
        openai=openai,
        repo=repo,
        user_id=user_id,
        log_text=daily_log,
        met=_met_people(records),
        tag=f"👻 [Nightly {date}]",
    )


async def generate_meeting_prep_nudge(
    *,
    openai: AsyncOpenAI,
    http,
    repo: ScheduleRepository,
    user_id: str,
    schedule: dict,
    lead_min: int = 15,
) -> str:
    """미팅 lead_min분 전(사용자 설정, 기본 15분) 준비 넛지 생성 (Killer Nudge — Meeting Prep).

    시스템 프롬프트의 {LEAD} 두 곳에 lead_min을 넣는다 — 기본 15분이면 시점을 고정하던 때의 프롬프트와 같다.

    컨텍스트 수집 전략:
    - 사용자 LTM: Ghost Distillation이 축적한 장기 기억 + 이 상대방에 대한 인물 기억(people)
    - 상대방 공개 정보: Serper 실시간 검색 (인물 기억의 소속(org)으로 검색어 보강)
    - 과거 만남 기록: 같은 상대와의 이전 일정·메모·별점·회고 (DB 직접 조회)
    - 최근 일정 히스토리: 단기 기억
    - 당일 인접 일정: 미팅 시작 전 3시간 안의 일정 (연속 미팅 피로 → 회복 넛지의 전조)
    - 근거 층: 그래프가 센 상대 인물별 지난 일정 건수·별점 평균 (몇 번째 만남인지 모델이 세지 않도록)
    LTM을 먼저 읽고(검색어 보강용), 나머지는 asyncio.gather로 병렬 수집한다.
    """
    with_who = schedule.get("with_who") or ""
    title = schedule.get("title", "")
    names = split_people(with_who)

    try:
        ltm = await repo.get_user_ltm(user_id=user_id)
    except Exception:
        logger.exception("미팅 준비 — LTM 로드 실패 (빈 기억으로 진행) | user_id=%s", user_id)
        ltm = {}
    if not isinstance(ltm, dict):
        ltm = {}

    people = ltm.get("people") if isinstance(ltm.get("people"), dict) else {}
    primary = names[0] if names else with_who
    key = find_person(people, primary)  # 회사명을 붙여 적어도 소속(org)이 같으면 같은 사람
    known = people[key] if key else {}
    # 기억 속 이름 + 소속으로 검색 — 회사명이 겹치지 않고, 적은 표기와 무관하게 검색어(캐시 키)가 같다
    search_name = f"{known.get('name') or primary} {known.get('org') or ''}".strip()

    person_info, history, meetings, ltm_ctx, adjacent, evidence = await asyncio.gather(
        fetch_person_info(http, search_name),
        fetch_history(repo, user_id),
        fetch_meeting_history(
            repo, user_id, names,
            until_date=str(schedule.get("date") or ""),
            exclude_id=schedule.get("id"),
            people=people,
        ),
        # 약어 해독 테이블 + LTM + 이 상대방에 대한 인물 기억 (코드 E_* 해석 가능하도록)
        fetch_ltm_context(repo, user_id, with_who),
        fetch_adjacent_schedules(repo, user_id, schedule),
        # 근거 층: 상대 인물별 지난 일정 건수·별점 평균 (코드가 센 값, 이 미팅 제외, 인물 키는 투영과 같은 find_person)
        fetch_person_evidence(
            repo, user_id, names,
            until_date=str(schedule.get("date") or ""),
            exclude_id=schedule.get("id"),
            people=people,
        ),
        return_exceptions=True,
    )

    # 개별 컨텍스트 수집 실패 시 폴백 (넛지 생성 자체는 중단하지 않음)
    person_info = person_info if isinstance(person_info, str) else "인물 정보 수집 실패"
    history     = history     if isinstance(history,     str)  else ""
    meetings    = meetings    if isinstance(meetings,    str)  else ""
    ltm_ctx     = ltm_ctx     if isinstance(ltm_ctx,     str)  else ""
    adjacent    = adjacent    if isinstance(adjacent,    str)  else ""
    evidence    = evidence    if isinstance(evidence,    str)  else ""

    cfg = get_settings()
    user_prompt = (
        f"[미팅 정보]\n제목: {title}\n날짜: {format_date(schedule.get('date'))}\n상대방: {with_who}\n\n"
        + (f"{adjacent}\n\n" if adjacent else "")  # 인접 일정이 없으면 섹션 자체를 넣지 않는다
        + f"[상대방 공개 정보]\n{person_info}\n\n"
        f"[과거 만남 기록]\n{meetings or '없음'}\n\n"
        + (f"{evidence}\n\n" if evidence else "")  # 근거가 없으면 섹션 자체를 넣지 않는다
        + f"{ltm_ctx or '[장기 기억 (LTM)]\n없음'}\n\n"
        f"[최근 일정 컨텍스트]\n{history}\n\n"
        "이 미팅을 위한 초간결 준비 브리핑을 작성하라."
    )

    return await _create_completion(
        openai,
        model=cfg.ai_model,
        messages=[
            {"role": "system", "content": _MEETING_PREP_SYSTEM_PROMPT.replace("{LEAD}", str(lead_min))},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.3,
    )
