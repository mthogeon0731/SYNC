"""외부 데이터 수집 서비스 (단기 기억 / 장기 기억 / 실시간 검색).

- 전역 state 직접 참조 없음 — 클라이언트 인자 주입
- fetch_realtime_data: @with_http_retry 적용
- fetch_history: user_id 기반 본인 데이터만 조회 (IDOR 방어 연동)
- fetch_ltm_context: LTM + 약어 해독 테이블 → AI 시스템 컨텍스트 문자열
- people_context / fetch_meeting_history: 일정에 등장한 사람에 대한 기억·과거 만남 기록
  (같은 사람 판정은 find_person — 회사명을 앞에 붙여 적어도 그 사람의 소속(org)과 같으면 같은 사람)
- fetch_adjacent_schedules: 당일 인접 일정(미팅 시작 전 3시간) — 연속 미팅 피로 판단 근거
- consecutive_chain: 쉬는 시간 없이 이어진 일정 사슬 — 미팅 준비 '연속:' 줄과 회복 넛지 공용
"""
from __future__ import annotations

import asyncio
import json
import logging
import re

import httpx
from cachetools import TTLCache

from app.core.config import get_settings
from app.core.retry import with_http_retry
from app.db.repository import ScheduleRepository
from app.utils.time import annotate_relative_dates, format_date, format_time, parse_time_to_float

logger = logging.getLogger(__name__)

# ── Serper 응답 캐시 ──────────────────────────────────────────────
# 동일 장소/인물 검색은 30분간 재사용 (Serper 비용 절감 + OpenAI 호출 감소)
# asyncio 단일 스레드 특성상 Lock 없이 안전 (CPython GIL 보장)
_location_cache: TTLCache[str, str] = TTLCache(maxsize=200, ttl=1800)
_person_cache:   TTLCache[str, str] = TTLCache(maxsize=200, ttl=3600)

# ── 인물 식별 (LTM people 키) ─────────────────────────────────────
_NOT_A_PERSON = frozenset({"", "나", "혼자", "나홀로", "없음", "-"})
_PEOPLE_SPLIT = re.compile(r"[,/&·]|\s및\s")


def person_key(name: str | None) -> str:
    """인물 식별 키: 공백 제거 + 소문자 + 존칭 '님' 제거 ('김 대표님' → '김대표'). 사람이 아니면 ""."""
    key = re.sub(r"\s+", "", name or "").lower().removesuffix("님")
    return "" if key in _NOT_A_PERSON else key


def split_people(with_who: str | None) -> list[str]:
    """with_who 문자열을 인물 목록으로 분리 ('김대표, 이팀장' → ['김대표', '이팀장'])."""
    return [n.strip() for n in _PEOPLE_SPLIT.split(with_who or "") if person_key(n)]


def find_person(people: object, name: str | None) -> str | None:
    """with_who 속 이름 → LTM people 키. 없으면 None.

    표기가 같거나, 둘의 차이가 앞에 붙은 그 사람의 소속(org)뿐일 때만 같은 사람으로 본다.
    '노바브릿지벤처스 정하윤 심사역' → org가 노바브릿지벤처스인 '정하윤심사역' (반대 방향도 같음).
    org를 모르는 기억은 표기가 같을 때만 — 호칭만 남은 기억('심사역')이 다른 심사역과 섞이지 않게.
    """
    key = person_key(name)
    if not key or not isinstance(people, dict):
        return None
    if isinstance(people.get(key), dict):
        return key
    # ponytail: org 표기가 정확히 같을 때만 (노바브릿지 ≠ 노바브릿지벤처스, '(주)' 변형 미지원) — 실데이터에 변형이 보이면 정규화 추가
    for k, p in people.items():
        org = person_key(str(p.get("org") or "")) if isinstance(p, dict) else ""
        core = key.removeprefix(org)
        if org and core and core == k.removeprefix(org):
            return k
    return None


def _other_company(with_who: str | None, core: str, org: str) -> bool:
    """동행인 중 '다른 회사명 + 같은 이름·호칭'(core)이 있으면 True — 동명 다른 회사 사람의 기록."""
    return any(
        (k := person_key(n)).endswith(core) and k.removesuffix(core) not in ("", org)
        for n in split_people(with_who)
    )


def ltm_core(ltm: object) -> dict:
    """people(인물 기억)을 뺀 LTM — 인물과 무관한 프롬프트의 토큰 절약용."""
    return {k: v for k, v in ltm.items() if k != "people"} if isinstance(ltm, dict) else {}


def people_context(ltm: object, names: list[str]) -> str:
    """LTM people에서 지정 인물의 기억을 프롬프트용 텍스트로 변환(같은 사람 판정은 find_person). 기억이 없으면 ""."""
    people = ltm.get("people") if isinstance(ltm, dict) else None
    if not isinstance(people, dict):
        return ""
    lines: list[str] = []
    for name in names:
        key = find_person(people, name)
        if not key:
            continue
        p = people[key]
        profile = " / ".join(str(x) for x in (p.get("org"), p.get("role"), p.get("relation")) if x)
        line = f"- {p.get('name') or name}" + (f" ({profile})" if profile else "")
        if p.get("facts"):
            line += f" | 사실: {'; '.join(map(str, p['facts']))}"
        if p.get("topics"):
            line += f" | 주제: {', '.join(map(str, p['topics']))}"
        if p.get("last_date"):
            line += f" | 최근 일정: {p['last_date']}"
        lines.append(line)
    return "\n".join(lines)


@with_http_retry
async def _post_serper(http: httpx.AsyncClient, api_key: str, payload: dict) -> dict:
    """Serper API POST. 네트워크 오류 시 자동 재시도."""
    resp = await http.post(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        json=payload,
    )
    resp.raise_for_status()
    return resp.json()


# ── 장소 검색 질의 선택 ───────────────────────────────────────────
_MEAL_WINDOWS = ((11.5, 14.0), (17.5, 20.5))  # 식사 시간대 — 여기에 걸치는 비식당 일정에는 '근처 맛집' 보조 검색
_CAFE_WINDOW = (13.5, 17.5)                    # 카페 시간대
_FOOD_CATEGORIES = frozenset({"식사", "카페"})
_CANDIDATE_RESULTS = 5                         # 주변 후보 검색 건수 (상호 하나보다 넓게)


def _overlaps(start: float, end: float, window: tuple[float, float]) -> bool:
    return start < window[1] and end > window[0]


def place_queries(location: str, kind: str, category: str, hour: float, duration: float) -> list[tuple[str, str, int]]:
    """장소 유형(venue/area)·카테고리·시간대로 Serper 질의를 고른다 → [(소제목, 질의, 건수)].

    - 상호(venue): 식당·카페는 메뉴·영업시간, 그 외(백화점·서점 …)는 영업시간·행사.
      식사·카페 시간대에 걸치는 비식당 상호에는 '근처 맛집/카페' 보조 질의를 붙인다(식사 우선).
    - 지역(area): 카테고리, 없으면 시간대에 맞는 추천 질의 하나.
    """
    if not location:
        return []
    start, end = hour, hour + duration
    meal = any(_overlaps(start, end, w) for w in _MEAL_WINDOWS)
    cafe = _overlaps(start, end, _CAFE_WINDOW)
    food = category in _FOOD_CATEGORIES
    if kind == "area":
        if category == "식사" or (not food and meal):
            what = "맛집"
        elif category == "카페" or (not food and cafe):
            what = "카페"
        else:
            what = "가볼 만한 곳"
        return [(f"주변 후보({what})", f"{location} {what} 추천", _CANDIDATE_RESULTS)]
    venue_q = f"{location} 메뉴 특징 영업시간" if food else f"{location} 영업시간 특징 행사 이벤트"
    queries = [("장소", venue_q, get_settings().serper_results)]
    if not food and (meal or cafe):
        what = "맛집" if meal else "카페"
        queries.append((f"주변 후보({what})", f"{location} 근처 {what} 추천", _CANDIDATE_RESULTS))
    return queries


async def _search_place(http: httpx.AsyncClient, query: str, num: int) -> str:
    """Serper 장소 검색 한 건. 질의 전체가 캐시 키. 실패 시 폴백 문장."""
    cached = _location_cache.get(query)
    if cached is not None:
        logger.debug("Serper 캐시 히트 | query=%s", query)
        return cached
    try:
        data = await _post_serper(http, get_settings().serper_api_key, {"q": query, "gl": "kr", "hl": "ko", "num": num})
        results = data.get("organic", [])
        result = "\n".join(f"- {r.get('title')}: {r.get('snippet')}" for r in results) if results else "검색 결과 없음"
        _location_cache[query] = result
        return result
    except httpx.HTTPError as exc:
        logger.warning("Serper 최종 실패 (폴백) | query_len=%d error=%s", len(query), type(exc).__name__)
        return "실시간 장소 정보를 가져올 수 없습니다."


async def fetch_realtime_data(
    http: httpx.AsyncClient, location: str, *, kind: str = "", category: str = "", hour: float = 0.0, duration: float = 1.0
) -> str:
    """장소 실시간 정보 → 프롬프트 텍스트. 질의는 place_queries가 고르고, 여러 건이면 병렬로 검색한다.

    형식: "장소: <location>\\n- …" 뒤에 "주변 후보(맛집):\\n- …" 블록이 붙을 수 있다. 장소가 없으면 "장소 정보 없음".
    """
    queries = place_queries(location, kind, category, hour, duration)
    if not queries:
        return "장소 정보 없음"
    bodies = await asyncio.gather(*(_search_place(http, q, num) for _, q, num in queries))
    return "\n".join(
        (f"{label}: {location}\n{body}" if label == "장소" else f"{label}:\n{body}")
        for (label, _, _), body in zip(queries, bodies)
    )


async def fetch_person_info(http: httpx.AsyncClient, person_name: str) -> str:
    """Serper API로 미팅 상대방의 공개 정보 검색. 캐시 히트 시 API 미호출. 실패 시 폴백."""
    if not person_name:
        return "상대방 정보 없음"

    cached = _person_cache.get(person_name)
    if cached is not None:
        logger.debug("Serper 캐시 히트 | person=%s", person_name)
        return cached

    cfg = get_settings()
    try:
        data = await _post_serper(
            http,
            cfg.serper_api_key,
            {"q": f"{person_name} 직함 이력 최근 활동", "gl": "kr", "hl": "ko", "num": cfg.serper_results},
        )
        results = data.get("organic", [])
        result = "\n".join(f"- {r.get('title')}: {r.get('snippet')}" for r in results[:3]) if results else "검색 결과 없음"
        _person_cache[person_name] = result
        return result
    except httpx.HTTPError as exc:
        # 검색어는 만나는 사람의 이름·소속이다 — 로그에 남기지 않는다
        logger.warning("Serper 인물 검색 최종 실패 (폴백) | query_len=%d error=%s", len(person_name), type(exc).__name__)
        return "실시간 인물 정보를 가져올 수 없습니다."


async def fetch_history(repo: ScheduleRepository, user_id: str) -> str:
    """단기 기억: 본인의 최근 일정 요약 (IDOR 방어 연동).

    user_id를 Repository에 전달하여 본인 것만 조회합니다.
    """
    try:
        cfg = get_settings()
        records = await repo.recent_history(user_id=user_id, limit=cfg.schedule_history_limit)
        if not records:
            return ""
        # 음식명(meal_habit)이 있으면 함께 — 인사이트가 최근 식사와 겹치지 않는 후보를 고르는 재료
        lines = "\n".join(
            f"- {r['title']} ({r['category']}" + (f" · {r['meal_habit']}" if r.get("meal_habit") else "") + ")"
            for r in records
        )
        return f"[사용자의 최근 일정 기록 (단기 기억)]\n{lines}"
    except Exception:
        logger.exception("단기 기억 로드 실패 | user_id=%s", user_id)
        return ""


async def fetch_ltm_context(repo: ScheduleRepository, user_id: str, with_who: str = "") -> str:
    """장기 기억(LTM) + 약어 해독 테이블 → AI 시스템 컨텍스트 문자열.

    glossary 코드(예: L_KJG)를 AI가 이해할 수 있도록 decode table을 함께 주입.
    인물 기억(people)은 전체를 싣지 않고 with_who에 등장한 사람의 기억만 주입한다.
    빈 LTM/glossary면 빈 문자열 반환 → 시스템 프롬프트에 불필요한 섹션 추가 방지.
    """
    try:
        ltm_res, glossary_res = await asyncio.gather(
            repo.get_user_ltm(user_id=user_id),
            repo.get_user_glossary(user_id=user_id),
            return_exceptions=True,
        )
        ltm      = ltm_res      if isinstance(ltm_res,      dict) else {}
        glossary = glossary_res if isinstance(glossary_res, list) else []

        if not ltm and not glossary:
            return ""

        parts: list[str] = []
        if glossary:
            decode_lines = "\n".join(
                f"  {g['code']} = {g['meaning']} ({g['category']})"
                for g in glossary
            )
            parts.append(f"[약어 해독 테이블]\n{decode_lines}")
        core = ltm_core(ltm)
        if core:
            parts.append(f"[장기 기억 (LTM)]\n{json.dumps(core, ensure_ascii=False)}")
        people_txt = people_context(ltm, split_people(with_who))
        if people_txt:
            parts.append(f"[함께하는 사람에 대한 기억]\n{people_txt}")

        return "\n\n".join(parts)
    except Exception:
        logger.exception("LTM 컨텍스트 로드 실패 | user_id=%s", user_id)
        return ""


async def fetch_meeting_history(
    repo: ScheduleRepository,
    user_id: str,
    names: list[str],
    *,
    until_date: str,
    exclude_id: str | None = None,
    people: dict | None = None,
) -> str:
    """인물별 과거 만남 기록(인물당 최근 5건) → 프롬프트 텍스트. 없거나 실패 시 "".

    people(LTM 인물 기억)을 주면, '회사명 + 기억 속 이름'으로 적힌 사람은 기억 속 이름으로 넓혀 찾는다
    (회사명 없이 적은 지난 기록까지). 넓혀 찾은 결과에서는 '다른 회사명 + 같은 이름' 기록(동명 다른 회사)을 뺀다.
    그 밖에는 적힌 이름 그대로 찾는다.
    """
    if not names or not until_date:
        return ""
    people = people if isinstance(people, dict) else {}
    searches: list[tuple[str, str, str]] = []  # (검색어, 회사명 뺀 이름 키, 소속 키) — 뒤의 둘은 넓혀 찾을 때만
    for name in names:
        key = find_person(people, name)
        stored = str(people[key].get("name") or "") if key else ""
        if stored and stored != name and stored in name:
            org = person_key(str(people[key].get("org") or ""))
            searches.append((stored, key.removeprefix(org), org))
        else:
            searches.append((name, "", ""))
    try:
        results = await asyncio.gather(*(
            repo.get_recent_meetings_with(
                user_id=user_id, name=term, until_date=until_date, exclude_id=exclude_id,
            )
            for term, _, _ in searches
        ))
    except Exception:
        logger.exception("과거 만남 기록 로드 실패 | user_id=%s", user_id)
        return ""

    lines: list[str] = []
    seen: set = set()
    for (_, core, org), rows in zip(searches, results):
        for r in rows:
            if r.get("id") in seen or (core and _other_company(r.get("with_who"), core, org)):
                continue
            seen.add(r.get("id"))
            parts = [f"{format_date(r.get('date'))} {r.get('title', '')}".strip()]
            if r.get("with_who"):
                parts.append(f"동행: {r['with_who']}")
            if r.get("rating") is not None:
                parts.append(f"별점 {r['rating']}/5")
            if r.get("rating_note"):  # 회고 속 상대 날짜에 만남 날짜에서 센 M/D (메모는 쓴 날을 몰라 그대로)
                parts.append(f'회고: "{annotate_relative_dates(r["rating_note"], r.get("date"))}"')
            if r.get("memo"):
                parts.append(f'메모: "{r["memo"]}"')
            lines.append("- " + " | ".join(parts))
    return "\n".join(lines)


_ADJACENT_WINDOW_HOURS = 3.0  # 미팅 시작 전 이 시간 안에 시작하거나 끝나는 일정만 '인접'으로 본다
_CHAIN_GAP_HOURS = 0.25       # 앞 일정 종료 ~ 다음 시작 간격이 이 이하면 '연달아'로 본다
# 연속 사슬을 끊는 카테고리 — scheduler._EXCLUDED_CATEGORIES 와 같은 목록 (순환 import 회피용 복제)
_BREAK_CATEGORIES = frozenset({"식사", "운동", "여가", "데이트", "쇼핑", "문화생활", "휴식"})


def _span(r: dict) -> tuple[float, float]:
    start = parse_time_to_float(r.get("hour"))
    return start, start + parse_time_to_float(r.get("duration"))


def _schedule_row(r: dict) -> str:
    start, end = _span(r)
    return f"- {format_time(start)}~{format_time(end)} [{r.get('category') or ''}] {r.get('title') or ''}"


def _before(rows: list[dict], schedule: dict) -> list[dict]:
    """schedule보다 먼저 시작하고, schedule 시작 전 3시간 안에 끝나거나 걸쳐 있는 당일 일정 (rows 순서 유지)."""
    start, _ = _span(schedule)
    return [
        r for r in rows
        if r.get("id") != schedule.get("id")
        and _span(r)[0] < start
        and _span(r)[1] >= start - _ADJACENT_WINDOW_HOURS
    ]


def consecutive_chain(rows: list[dict], schedule: dict) -> list[dict]:
    """schedule 바로 앞에서부터 15분 이하 간격으로 이어지는 업무성 일정 사슬 (시간순).

    휴식성 카테고리를 만나거나 간격이 15분을 넘으면 끊긴다. 건수는 모델이 아니라 코드가 센다.
    미팅 준비 넛지의 '연속:' 줄과 회복 넛지가 같은 규칙을 쓴다. rows: 당일 일정 (hour 오름차순).
    """
    chain: list[dict] = []
    cursor = _span(schedule)[0]
    for r in reversed(_before(rows, schedule)):
        s, e = _span(r)
        if e < cursor - _CHAIN_GAP_HOURS or (r.get("category") or "") in _BREAK_CATEGORIES:
            break
        chain.append(r)
        cursor = s
    return chain[::-1]


async def fetch_adjacent_schedules(repo: ScheduleRepository, user_id: str, schedule: dict) -> str:
    """당일 인접 일정: 미팅 시작 전 3시간 안에 시작하거나 끝나는 일정 + 이 미팅 → 프롬프트 텍스트.

    연속 미팅 피로를 짚을 근거(회복 넛지의 전조). 인접 일정이 없거나 실패 시 "".
    """
    date = str(schedule.get("date") or "")
    if not date:
        return ""
    try:
        rows = await repo.list_by_date(user_id=user_id, date=date)
    except Exception:
        logger.exception("당일 인접 일정 로드 실패 | user_id=%s date=%s", user_id, date)
        return ""

    before = _before(rows, schedule)
    if not before:
        return ""

    chain = consecutive_chain(rows, schedule)
    if len(chain) >= 2:
        names = ", ".join(f"{r.get('title') or ''} {format_time(_span(r)[0])}" for r in chain)
        chain_txt = f"연속: 바로 앞 {len(chain)}건({names})이 15분 이하 간격으로 이어짐"
    else:
        chain_txt = "연속: 없음"

    rows_txt = [_schedule_row(r) for r in before] + [_schedule_row(schedule) + " (이 미팅)", chain_txt]
    return "[당일 인접 일정]\n" + "\n".join(rows_txt)


async def fetch_happiness_report(repo: ScheduleRepository, user_id: str) -> str:
    """행복도 컨텍스트: schedules 테이블에서 최근 별점 있는 일정을 읽어 포맷팅.

    데이터 없으면 "" 반환 → 시스템 프롬프트에 쓰레기값 유입 방지.
    """
    try:
        records = await repo.get_recent_rated_schedules(user_id=user_id, limit=10)
        if not records:
            return ""

        lines: list[str] = []
        for r in records:
            rating   = r.get("rating", "?")
            title    = r.get("title", "")
            category = r.get("category", "")
            date     = format_date(r.get("date"))
            note     = annotate_relative_dates(r.get("rating_note"), r.get("date"))
            ach      = r.get("achievement") or ""
            phy      = r.get("physical_status") or ""
            exp      = r.get("expense_context") or ""

            meta_parts = [f"별점: {rating}/5"]
            if ach:
                meta_parts.append(f"성취: {ach}")
            if phy:
                meta_parts.append(f"신체: {phy}")
            if exp:
                meta_parts.append(f"지출: {exp}")
            if note:
                meta_parts.append(f'회고: "{note}"')

            lines.append(f"[{date}] {category} | {title} | {' | '.join(meta_parts)}")

        return "[사용자 최근 행복도 기록]\n" + "\n".join(lines)
    except Exception:
        logger.exception("행복도 컨텍스트 로드 실패 | user_id=%s", user_id)
        return ""
