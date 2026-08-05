"""외부 데이터 수집 서비스 (단기 기억 / 장기 기억 / 실시간 검색).

- 전역 state 직접 참조 없음 — 클라이언트 인자 주입
- fetch_realtime_data: @with_http_retry 적용
- fetch_history: user_id 기반 본인 데이터만 조회 (IDOR 방어 연동)
- fetch_ltm_context: LTM + 약어 해독 테이블 → AI 시스템 컨텍스트 문자열
"""
from __future__ import annotations

import asyncio
import json
import logging

import httpx
from cachetools import TTLCache

from app.core.config import get_settings
from app.core.retry import with_http_retry
from app.db.repository import ScheduleRepository

logger = logging.getLogger(__name__)

# ── Serper 응답 캐시 ──────────────────────────────────────────────
# 동일 장소/인물 검색은 30분간 재사용 (Serper 비용 절감 + OpenAI 호출 감소)
# asyncio 단일 스레드 특성상 Lock 없이 안전 (CPython GIL 보장)
_location_cache: TTLCache[str, str] = TTLCache(maxsize=200, ttl=1800)
_person_cache:   TTLCache[str, str] = TTLCache(maxsize=200, ttl=3600)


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


async def fetch_realtime_data(http: httpx.AsyncClient, query: str) -> str:
    """Serper API로 장소 실시간 정보를 검색. 캐시 히트 시 API 미호출. 실패 시 폴백."""
    if not query:
        return "장소 정보 없음"

    cached = _location_cache.get(query)
    if cached is not None:
        logger.debug("Serper 캐시 히트 | location=%s", query)
        return cached

    cfg = get_settings()
    try:
        data = await _post_serper(
            http,
            cfg.serper_api_key,
            {"q": f"{query} 메뉴 특징 영업시간", "gl": "kr", "hl": "ko", "num": cfg.serper_results},
        )
        results = data.get("organic", [])
        result = "\n".join(f"- {r.get('title')}: {r.get('snippet')}" for r in results) if results else "검색 결과 없음"
        _location_cache[query] = result
        return result
    except httpx.HTTPError as exc:
        logger.warning("Serper 최종 실패 (폴백) | error=%s", exc)
        return "실시간 장소 정보를 가져올 수 없습니다."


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
        logger.warning("Serper 인물 검색 최종 실패 (폴백) | query=%s error=%s", person_name, exc)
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
        lines = "\n".join(f"- {r['title']} ({r['category']})" for r in records)
        return f"[사용자의 최근 일정 기록 (단기 기억)]\n{lines}"
    except Exception:
        logger.exception("단기 기억 로드 실패 | user_id=%s", user_id)
        return ""


async def fetch_ltm_context(repo: ScheduleRepository, user_id: str) -> str:
    """장기 기억(LTM) + 약어 해독 테이블 → AI 시스템 컨텍스트 문자열.

    glossary 코드(예: L_KJG)를 AI가 이해할 수 있도록 decode table을 함께 주입.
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
        if ltm:
            parts.append(f"[장기 기억 (LTM)]\n{json.dumps(ltm, ensure_ascii=False)}")

        return "\n\n".join(parts)
    except Exception:
        logger.exception("LTM 컨텍스트 로드 실패 | user_id=%s", user_id)
        return ""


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
            date     = r.get("date", "")
            note     = r.get("rating_note") or ""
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
