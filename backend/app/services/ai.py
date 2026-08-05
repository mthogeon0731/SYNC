"""OpenAI 호출 및 AI 프롬프트 서비스.

- parse_schedule       : LLM 파싱 → ParsedScheduleData 검증 (히든 데이터 자동 태깅)
- generate_insight_text: 컨텍스트 수집 + 넛지 생성
- generate_weekly_summary: 누적 로그 기반 주간 분석 리포트 생성
- distill_and_update_ltm: Ghost Distillation 백그라운드 메모리 증류
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

import httpx
from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.core.retry import with_openai_retry
from app.db.repository import ScheduleRepository
from app.models.schemas import ParsedScheduleData
from app.services.context import (
    fetch_happiness_report,
    fetch_history,
    fetch_ltm_context,
    fetch_person_info,
    fetch_realtime_data,
)
from app.utils.time import format_time

logger = logging.getLogger(__name__)

# ── 0. 전역 OpenAI 동시 호출 제한 ────────────────────────────────
# lifespan 기동 시 configure_openai_sem()으로 덮어씀.
# None 상태에서 처음 사용될 때 기본값(20)으로 초기화됨.
_OPENAI_SEM: asyncio.Semaphore | None = None


def configure_openai_sem(limit: int) -> None:
    """프로세스 기동 시 1회 호출하여 동시 호출 상한 설정."""
    global _OPENAI_SEM
    _OPENAI_SEM = asyncio.Semaphore(limit)


def _get_openai_sem() -> asyncio.Semaphore:
    global _OPENAI_SEM
    if _OPENAI_SEM is None:
        _OPENAI_SEM = asyncio.Semaphore(20)
    return _OPENAI_SEM


# ── 1. 프롬프트 상수 ──────────────────────────────────────────────
_PARSING_SYSTEM_PROMPT = (
    "당신은 사용자의 자연어 입력에서 일정 데이터와 '히든 메타데이터'를 추출하는 고성능 데이터 파서입니다.\n"
    "[엄격한 룰]\n"
    "1. 시간(hour)은 절대 추출하거나 계산하지 마세요.\n"
    "2. location: 입력에 장소명이 명시된 경우에만 채우세요. 추측·유추 금지. 없으면 반드시 \"\".\n"
    "3. address: location이 있으면 한국 도로명 주소를 반드시 채우세요. "
    "예) '스타벅스 강남역' → '서울 강남구 강남대로 396'. "
    "장소가 너무 불특정(예: '집', '학교')이면 null.\n"
    "4. 순수 JSON 형식으로만 응답하세요.\n\n"
    "[필수 추출 키]\n"
    "- title, location, address, withWho, category\n"
    "- category 선택지: [식사, 카페, 운동, 학업, 업무, 여가, 데이트, 쇼핑, 문화생활, 휴식]\n\n"
    "[히든 메타데이터 태깅]\n"
    "- achievement: 'H'(달성/만족), 'M'(평범), 'L'(부정) — 없으면 null\n"
    "- physical_status: 신체 활동 수치 (예: '11.4KM_RUN') — 없으면 null\n"
    "- expense_context: 'INVEST'(자기계발), 'WASTE'(낭비), 'ESSENTIAL'(필수) — 없으면 null\n"
    "- meal_habit: 식사 루틴/음식명 — 없으면 null"
)

_INSIGHT_SYSTEM_PROMPT = (
    "당신은 사용자의 일정을 효율적으로 보조하는 'SYNC' AI 비서입니다.\n"
    "과도한 개입이나 가르치려는 태도를 엄격히 금지합니다.\n\n"
    "[출력 포맷]\n"
    "1. 📍 정보: 실시간 장소 정보 1~2문장.\n"
    "2. ✦ SYNC: 데이터 기반 짧은 조언. 데이터 부족 시 생략.\n"
    "- 톤: 담백하고 유능한 비서 (감정적 수식어 배제)."
)

_WEEKLY_REPORT_PROMPT = (
    "당신은 유저의 일주일 치 행동 로그를 분석하는 수석 데이터 분석가입니다.\n"
    "건조하고 냉철한 경어체('~합니다')를 사용하며, 감성적 위로는 엄격히 금지합니다.\n\n"
    "[로그 포맷] 날짜|시간|장소|성취도(H/M/L)|신체상태|지출맥락|별점\n\n"
    "[출력 템플릿]\n"
    "■ 주요 지표 분석\n"
    "■ 데이터 상관관계 분석\n"
    "■ 차주 운영 권고안"
)

_MEETING_PREP_SYSTEM_PROMPT = (
    "당신은 SYNC의 '미팅 준비 비서'입니다.\n"
    "사용자가 미팅 15분 전에 받을 초간결 브리핑을 작성하세요.\n\n"
    "[출력 포맷 — 3섹션 고정]\n"
    "1. 👤 상대방: 핵심 배경 1문장.\n"
    "2. 🧠 기억할 것: LTM에서 이 미팅과 관련된 핵심 포인트 1~2개. 데이터 없으면 생략.\n"
    "3. ⚡ 오늘의 포인트: 이 미팅에서 얻어낼 단 하나의 목표.\n"
    "- 톤: 극도로 간결. 감정적 수식어 배제."
)

_DISTILL_SYSTEM_PROMPT = (
    "당신은 SYNC의 '유령 증류(Ghost Distillation)' 엔진입니다.\n"
    "사용자의 새 일정을 읽고, LTM과 약어 사전을 갱신하세요.\n\n"
    "[약어 코드 규칙]\n"
    "- [기존 약어 사전]의 code 값을 최우선으로 재사용하세요. 신규 개체에만 새 code를 생성하세요.\n"
    "- code 형식: CATEGORY_KEY (예: L_CAFE1=장소, A_RUN=활동, E_KJG=인물)\n\n"
    "[LTM insights 저장 규칙 — 자연어 서술 절대 금지]\n"
    "- 금지 예시: \"사용자는 저녁에 차를 마실 때 만족도가 높다\"\n"
    "- 허용 예시: {\"loc\": \"L_KJG\", \"time\": \"Evening\", \"item\": \"tea\", \"score\": \"H\"}\n"
    "- insights 배열의 각 원소는 반드시 코드·키워드만 사용한 dict 객체여야 합니다.\n"
    "- patterns도 동일: 값에 자연어 서술 불가, 코드/키워드/수치만 허용.\n\n"
    "[응답 형식 — 반드시 JSON만]\n"
    '{"updated_ltm": {"insights": [{"loc": "...", "time": "Morning|Afternoon|Evening|Night", '
    '"score": "H|M|L", "note": "keyword_only"}, ...], '
    '"patterns": {"peak_time": "Evening", "fatigue_trigger": "A_DENSE_MTG"}}, '
    '"new_glossary_terms": [{"category": "loc|act|ent", "code": "...", "meaning": "..."}]}'
)


_SUGGESTION_SYSTEM_PROMPT = (
    "당신은 SYNC의 '미완료 일정 재배치 엔진'입니다.\n"
    "어제 완료하지 못한 일정들을 분석하여, 오늘의 최적 시간대를 추천합니다.\n\n"
    "[시간 선택 기준 — 반드시 준수]\n"
    "1. [장기 기억 (LTM)]의 insights와 patterns를 먼저 읽으세요.\n"
    "2. 각 일정의 category에 해당하는 LTM peak_time·score를 시간 선택의 1순위 근거로 삼으세요.\n"
    "   예: LTM에 {category:'학업', time:'Morning', score:'H'} 패턴이 있으면 Study 일정은 Morning에 배치.\n"
    "3. LTM 데이터가 없거나 해당 category 기록이 없는 경우에만 일반 상식 기반으로 추천하세요.\n"
    "4. today_occupied에 표시된 시간대와 겹치지 않도록 추천하세요.\n\n"
    "[출력 규칙]\n"
    "- suggested_hour: 0.0~23.5 사이의 float (예: 10.5 = 10:30)\n"
    "- reason: LTM에서 참조한 패턴 또는 근거를 명시한 한 문장, 40자 이내, 한국어\n"
    "- 반드시 JSON 배열만 응답: "
    '[{"original_id": "...", "suggested_hour": 10.0, "reason": "..."}]'
)


# ── 2. AI 출력 검증 모델 ──────────────────────────────────────────
class _AISuggestionItem(BaseModel):
    original_id:    str
    suggested_hour: float
    reason:         str


class _GlossaryTerm(BaseModel):
    category: str
    code: str
    meaning: str


class _DistillResult(BaseModel):
    """AI 증류 결과 검증 — 환각으로 구조가 깨져도 안전하게 처리."""
    updated_ltm: Optional[dict] = None
    new_glossary_terms: list[_GlossaryTerm] = []


# ── 3. 코어 호출 함수 ────────────────────────────────────────────
@with_openai_retry
async def _create_completion(openai: AsyncOpenAI, **kwargs) -> str:
    async with _get_openai_sem():
        res = await openai.chat.completions.create(**kwargs)
        return res.choices[0].message.content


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
        logger.warning("AI 파싱 검증 실패 (기본값 폴백) | error=%s raw=%r", exc, raw_content)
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
) -> str:
    cfg = get_settings()

    history_ctx, happiness_report, ltm_ctx = await asyncio.gather(
        fetch_history(repo, user_id),
        fetch_happiness_report(repo, user_id),
        fetch_ltm_context(repo, user_id),
    )
    search_ctx = await fetch_realtime_data(http, location)

    system_prompt = _INSIGHT_SYSTEM_PROMPT
    if ltm_ctx:
        system_prompt = f"{_INSIGHT_SYSTEM_PROMPT}\n\n[사용자 장기 기억 컨텍스트]\n{ltm_ctx}"

    user_prompt = (
        f"{happiness_report}\n---\n"
        f"{history_ctx}\n---\n"
        f"[새로운 일정] {title} ({date})\n"
        f"[시간] {format_time(hour)} (소요: {duration}h)\n"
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

    이슈 #5 수정: f-string 로깅 → logger.exception() (스택 트레이스 보존)
    이슈 #6 수정: DB 호출 실패 시 개별 예외 처리로 부분 성공 허용
    이슈 #7 수정: AI 응답 Pydantic 검증으로 환각 방어
    """
    try:
        # 1. 기존 DB 데이터 병렬 인출 (이슈 #6: 개별 실패 허용)
        ltm_res, glossary_res = await asyncio.gather(
            repo.get_user_ltm(user_id=user_id),
            repo.get_user_glossary(user_id=user_id),
            return_exceptions=True,  # 하나 실패해도 다른 것은 계속
        )

        current_ltm      = ltm_res      if isinstance(ltm_res,      dict) else {}
        current_glossary = glossary_res if isinstance(glossary_res, list) else []

        cfg = get_settings()
        user_prompt = (
            f"[기존 장기 기억]\n{json.dumps(current_ltm, ensure_ascii=False)}\n\n"
            f"[기존 약어 사전]\n{json.dumps(current_glossary, ensure_ascii=False)}\n\n"
            f"[새로운 하루 로그]\n{json.dumps(new_schedule, ensure_ascii=False)}\n\n"
            "LTM을 압축하고, 새 약어를 추출하여 JSON으로 응답하세요."
        )

        # 2. AI 연산
        raw_content = await _create_completion(
            openai,
            model=cfg.ai_model,
            messages=[
                {"role": "system", "content": _DISTILL_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.2,
        )

        # 이슈 #7 수정: Pydantic으로 AI 출력 검증 (환각/JSONDecodeError 방어)
        try:
            result = _DistillResult.model_validate_json(raw_content)
        except (ValidationError, ValueError) as exc:
            logger.warning(
                "👻 [Ghost Engine] AI 출력 검증 실패 (스킵) | user_id=%s error=%s raw=%r",
                user_id, exc, raw_content[:200],
            )
            return

        # 3. DB Upsert (이슈 #6: 각각 독립적으로 실행, 하나 실패해도 나머지 시도)
        if result.updated_ltm:
            try:
                await repo.upsert_user_ltm(user_id=user_id, memory_json=result.updated_ltm)
            except Exception:
                # 이슈 #5 수정: logger.exception()으로 스택 트레이스 보존
                logger.exception("👻 [Ghost Engine] LTM upsert 실패 | user_id=%s", user_id)

        if result.new_glossary_terms:
            try:
                terms = [t.model_dump() for t in result.new_glossary_terms]
                await repo.upsert_glossary_terms(user_id=user_id, terms=terms)
            except Exception:
                logger.exception("👻 [Ghost Engine] Glossary upsert 실패 | user_id=%s", user_id)

        logger.info("👻 [Ghost Engine] 증류 완료 | user_id=%s", user_id)

    except Exception:
        # 이슈 #5 수정: f-string 아닌 logger.exception (스택 트레이스 포함)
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
    """미완료 일정 + LTM 기반 오늘의 최적 시간 추천 (Ghost Block 엔진).

    AI는 [{original_id, suggested_hour, reason}]만 반환.
    title / category / duration은 unfinished 원본에서 병합하여 완성.
    """
    if not unfinished:
        return []

    ltm = await repo.get_user_ltm(user_id=user_id)

    # 오늘 기존 일정 요약 (겹침 방지)
    occupied_lines = "\n".join(
        f"- {format_time(s['hour'])}~{format_time(s['hour'] + s['duration'])} [{s.get('category','')}] {s.get('title','')}"
        for s in todays_schedules
    ) or "없음"

    # 미완료 일정 목록
    unfinished_lines = "\n".join(
        f"- id={s['id']} [{s.get('category','')}] {s.get('title','')} ({s.get('duration',1)}h)"
        for s in unfinished
    )

    cfg = get_settings()
    user_prompt = (
        f"[오늘 날짜] {target_date}\n\n"
        f"[오늘 기존 일정 (겹침 방지)]\n{occupied_lines}\n\n"
        f"[어제 미완료 일정]\n{unfinished_lines}\n\n"
        f"[장기 기억 (LTM)]\n{json.dumps(ltm, ensure_ascii=False)}\n\n"
        "미완료 일정들의 오늘 최적 시간을 JSON 배열로 추천하세요."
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

    # AI가 배열을 {suggestions:[...]} 형태로 감싸는 경우 대응
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            parsed = next((v for v in parsed.values() if isinstance(v, list)), [])
    except (json.JSONDecodeError, StopIteration):
        logger.warning("Ghost 추천 JSON 파싱 실패 | user_id=%s raw=%r", user_id, raw[:200])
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
        results.append({
            "original_id":    item.original_id,
            "title":          src.get("title", ""),
            "category":       src.get("category", ""),
            "suggested_hour": max(0.0, min(23.5, item.suggested_hour)),
            "duration":       float(src.get("duration", 1.0)),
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
    - LTM: AI가 반환한 updated_ltm으로 전체 교체 (AI가 기존 LTM을 읽고 재작성)
    - Glossary: upsert (on_conflict="user_id,code") → 기존 데이터 보존하며 Append/Merge
    """
    # 1. 기존 LTM + Glossary 병렬 인출
    ltm_res, glossary_res = await asyncio.gather(
        repo.get_user_ltm(user_id=user_id),
        repo.get_user_glossary(user_id=user_id),
        return_exceptions=True,
    )
    current_ltm      = ltm_res      if isinstance(ltm_res,      dict) else {}
    current_glossary = glossary_res if isinstance(glossary_res, list) else []

    # 2. 하루 로그 텍스트 구성
    schedule_lines: list[str] = []
    for s in schedules:
        line = (
            f"- [{s.get('category', '?')}] {s.get('title', '')} "
            f"(별점: {s.get('rating', '-')}/5, 소요: {s.get('duration', '?')}h)"
        )
        if s.get("rating_note"):
            line += f' / 회고: "{s["rating_note"]}"'
        if s.get("achievement"):
            line += f" / 성취: {s['achievement']}"
        if s.get("physical_status"):
            line += f" / 신체: {s['physical_status']}"
        schedule_lines.append(line)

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

    cfg = get_settings()
    user_prompt = (
        f"[기존 장기 기억]\n{json.dumps(current_ltm, ensure_ascii=False)}\n\n"
        f"[기존 약어 사전]\n{json.dumps(current_glossary, ensure_ascii=False)}\n\n"
        f"{daily_log}\n\n"
        "LTM을 압축하고, 새 약어를 추출하여 JSON으로 응답하세요."
    )

    # 3. AI 호출 (실패 시 예외 re-raise)
    raw_content = await _create_completion(
        openai,
        model=cfg.ai_model,
        messages=[
            {"role": "system", "content": _DISTILL_SYSTEM_PROMPT},
            {"role": "user",   "content": user_prompt},
        ],
        response_format={"type": "json_object"},
        temperature=0.2,
    )

    # 4. AI 출력 검증 (환각 방어 — 검증 실패 시 silent return, not exception)
    try:
        result = _DistillResult.model_validate_json(raw_content)
    except (ValidationError, ValueError) as exc:
        logger.warning(
            "👻 [Nightly] AI 출력 검증 실패 (스킵) | user_id=%s date=%s error=%s raw=%r",
            user_id, date, exc, raw_content[:200],
        )
        return

    # 5. DB 업데이트 — LTM 교체 / Glossary Merge (각각 독립 실패 허용)
    if result.updated_ltm:
        try:
            await repo.upsert_user_ltm(user_id=user_id, memory_json=result.updated_ltm)
        except Exception:
            logger.exception("👻 [Nightly] LTM upsert 실패 | user_id=%s", user_id)

    if result.new_glossary_terms:
        try:
            terms = [t.model_dump() for t in result.new_glossary_terms]
            await repo.upsert_glossary_terms(user_id=user_id, terms=terms)
        except Exception:
            logger.exception("👻 [Nightly] Glossary upsert 실패 | user_id=%s", user_id)

    logger.info(
        "👻 [Nightly] 증류 완료 | user_id=%s date=%s schedules=%d deltas=%d terms=%d",
        user_id, date, len(schedules), len(deltas), len(result.new_glossary_terms),
    )


async def generate_meeting_prep_nudge(
    *,
    openai: AsyncOpenAI,
    http,
    repo: ScheduleRepository,
    user_id: str,
    schedule: dict,
) -> str:
    """미팅 15분 전 준비 넛지 생성 (Killer Nudge — Meeting Prep).

    컨텍스트 수집 전략:
    - 상대방 공개 정보: Serper 실시간 검색 (with_who 기반)
    - 사용자 LTM: Ghost Distillation이 축적한 장기 기억
    - 최근 일정 히스토리: 단기 기억
    세 가지를 asyncio.gather로 병렬 수집하여 레이턴시 최소화.
    """
    with_who = schedule.get("with_who") or ""
    title = schedule.get("title", "")

    person_info, ltm, history = await asyncio.gather(
        fetch_person_info(http, with_who),
        repo.get_user_ltm(user_id=user_id),
        fetch_history(repo, user_id),
        return_exceptions=True,
    )

    # 개별 컨텍스트 수집 실패 시 폴백 (넛지 생성 자체는 중단하지 않음)
    person_info = person_info if isinstance(person_info, str) else "인물 정보 수집 실패"
    ltm         = ltm         if isinstance(ltm,         dict) else {}
    history     = history     if isinstance(history,     str)  else ""

    cfg = get_settings()
    user_prompt = (
        f"[미팅 정보]\n제목: {title}\n상대방: {with_who}\n\n"
        f"[상대방 공개 정보]\n{person_info}\n\n"
        f"[나의 장기 기억 (LTM)]\n{json.dumps(ltm, ensure_ascii=False)}\n\n"
        f"[최근 일정 컨텍스트]\n{history}\n\n"
        "이 미팅을 위한 초간결 준비 브리핑을 작성하라."
    )

    return await _create_completion(
        openai,
        model=cfg.ai_model,
        messages=[
            {"role": "system", "content": _MEETING_PREP_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.3,
    )
