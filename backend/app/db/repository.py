"""Supabase DB 접근을 전담하는 Repository.

설계 원칙:
1. IDOR 방어     : 모든 공개 메서드는 user_id를 keyword-only 인자로 받습니다.
2. Unbounded Query 방어: 배열 반환 메서드는 반드시 .limit()을 적용합니다.
3. 업데이트 감지 : update()가 실제 변경된 행 수를 반환합니다.
4. 트랜잭션 대비 : call_rpc()로 Supabase PostgreSQL RPC 함수를 호출합니다.
5. 비동기 네이티브: AsyncClient 사용, asyncio.to_thread 없음.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from supabase import AsyncClient

logger = logging.getLogger(__name__)

_DEFAULT_HARD_LIMIT = 200
# in 필터에 한 번에 싣는 값 수 — 값들이 GET 주소에 실리므로, 대상이 수백 명이어도 주소 길이 한도에 걸리지 않게 나눠 보낸다
_IN_CHUNK = 100

# 알림 설정 기본값 — user_settings에 행이 없는 사용자는 이 값으로 본다 (미팅 준비 브리핑 15분 전 · 회복 휴식 자동 추가 켜짐)
USER_SETTINGS_DEFAULTS: dict[str, Any] = {"briefing_lead_min": 15, "recovery_auto": True}


class ScheduleRepository:
    _TABLE = "schedules"

    def __init__(self, client: AsyncClient, hard_limit: int = _DEFAULT_HARD_LIMIT) -> None:
        self._db = client
        self._hard_limit = hard_limit

    # ── 읽기 ─────────────────────────────────────────────────────
    async def list_by_date(self, *, user_id: str, date: str) -> list[dict]:
        res = (
            await self._db.table(self._TABLE)
            .select("*")
            .eq("user_id", user_id)
            .eq("date", date)
            .order("hour")
            .limit(self._hard_limit)
            .execute()
        )
        if len(res.data) == self._hard_limit:
            logger.warning(
                "list_by_date 하드 상한 도달(%d) | user_id=%s date=%s",
                self._hard_limit, user_id, date,
            )
        return res.data

    async def recent_history(self, *, user_id: str, limit: int) -> list[dict]:
        # meal_habit: 인사이트 프롬프트가 최근 식사와 겹치지 않는 후보를 고르는 재료
        res = (
            await self._db.table(self._TABLE)
            .select("title, category, insight, meal_habit")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return res.data

    async def get_schedule(self, *, user_id: str, schedule_id: str) -> dict | None:
        """단건 조회 — 본인 소유가 아니면 None."""
        res = (
            await self._db.table(self._TABLE)
            .select("*")
            .eq("id", schedule_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None

    async def get_recent_meetings_with(
        self,
        *,
        user_id: str,
        name: str,
        until_date: str,
        exclude_id: str | None = None,
        limit: int = 5,
    ) -> list[dict]:
        """특정 인물과의 과거 일정(최신순) — 미팅 준비 넛지 '기억할 것'의 근거 데이터."""
        query = (
            self._db.table(self._TABLE)
            .select("id, date, title, with_who, memo, rating, rating_note")
            .eq("user_id", user_id)
            .ilike("with_who", f"%{name}%")
            .lte("date", until_date)
        )
        if exclude_id:
            query = query.neq("id", exclude_id)
        res = await query.order("date", desc=True).limit(limit).execute()
        return res.data

    # ── 쓰기 ─────────────────────────────────────────────────────
    async def insert(self, record: dict) -> dict:
        """삽입. Returns: 저장된 행(id 포함, 없으면 {}) — 그래프 투영이 일정 id를 쓴다."""
        assert "user_id" in record, "insert: user_id 누락 — IDOR 방어 실패"
        res = await self._db.table(self._TABLE).insert(record).execute()
        return res.data[0] if res.data else {}

    async def update(self, *, user_id: str, schedule_id: str, data: dict) -> int:
        """수정. Returns: 실제 업데이트된 행 수 (0 = 대상 없음/타인 소유)."""
        res = (
            await self._db.table(self._TABLE)
            .update(data)
            .eq("id", schedule_id)
            .eq("user_id", user_id)
            .execute()
        )
        updated_count = len(res.data) if res.data else 0
        if updated_count == 0:
            logger.warning(
                "update 0행 | schedule_id=%s user_id=%s", schedule_id, user_id,
            )
        return updated_count

    async def delete(self, *, user_id: str, schedule_id: str) -> int:
        """삭제. Returns: 실제 삭제된 행 수."""
        res = (
            await self._db.table(self._TABLE)
            .delete()
            .eq("id", schedule_id)
            .eq("user_id", user_id)
            .execute()
        )
        return len(res.data) if res.data else 0

    # ── 보고서용 데이터 ──────────────────────────────────────────
    async def get_unrated_schedules_for_date(self, *, user_id: str, date: str) -> list[dict]:
        """미완료(미평가) 일정 조회 — Ghost Block 추천 엔진 전용.

        rating IS NULL = 별점을 남기지 않은 일정 = MVP에서 미완료로 간주.
        Google Calendar에서 가져온 일정(google_event_id 있음)은 별점이 없을 뿐 '미완료'가 아니므로 제외.
        """
        res = (
            await self._db.table(self._TABLE)
            .select("id, title, category, hour, duration, location")
            .eq("user_id", user_id)
            .eq("date", date)
            .filter("rating", "is", "null")
            .filter("google_event_id", "is", "null")
            .limit(self._hard_limit)
            .execute()
        )
        return res.data

    async def get_recent_rated_schedules(self, *, user_id: str, limit: int = 10) -> list[dict]:
        """AI 행복도 컨텍스트 생성용 — 최근 별점 있는 일정 조회.

        rating IS NOT NULL인 레코드만 반환. rating_note(회고 텍스트)도 포함.
        일일 넛지 프롬프트용이므로 limit을 작게 유지 (토큰 절약).
        """
        res = (
            await self._db.table(self._TABLE)
            .select(
                "title, category, rating, rating_note, date, "
                "achievement, physical_status, expense_context"
            )
            .eq("user_id", user_id)
            .filter("rating", "not.is", "null")
            .order("date", desc=True)
            .limit(limit)
            .execute()
        )
        return res.data

    async def get_report_data(self, *, user_id: str, limit: int = 50) -> list[dict]:
        """행복 보고서 생성용 — 별점 있는 레코드 + 히든 필드 포함.

        이슈 #11 수정: .gt(0) → .filter('not.is', 'null')
            .gt('rating', 0)은 rating=0.0을 제외하지만
            별점 미기입(.null)과 0점은 구별이 필요.
            IS NOT NULL이 의미상 정확하며 0.x 점수도 포함.

        이슈 #13 수정: 히든 필드(achievement, physical_status 등) select에 추가.
            레이더 차트 버킷 계산에 사용되는 컬럼들.
        hour·with_who·rating_note: 리포트 프롬프트가 시간대 대비·동행·회고 인용에 쓰는 재료.
        """
        res = (
            await self._db.table(self._TABLE)
            .select(
                "title, category, duration, rating, date, hour, with_who, rating_note, "
                "achievement, physical_status, expense_context"  # 이슈 #13 수정
            )
            .eq("user_id", user_id)
            .filter("rating", "not.is", "null")  # 이슈 #11 수정: IS NOT NULL
            .order("date", desc=True)
            .limit(limit)
            .execute()
        )
        return res.data

    # ── 알림 설정 (user_settings — 행이 없으면 기본값) ───────────
    async def get_user_settings(self, *, user_id: str) -> dict:
        """사용자 알림 설정 {briefing_lead_min, recovery_auto}. 행이 없으면 기본값."""
        res = (
            await self._db.table("user_settings")
            .select("briefing_lead_min, recovery_auto")
            .eq("user_id", user_id)
            .execute()
        )
        return {**USER_SETTINGS_DEFAULTS, **(res.data[0] if res.data else {})}

    async def upsert_user_settings(self, *, user_id: str, data: dict) -> dict:
        """알림 설정 저장 (사용자당 한 행). 저장된 설정을 돌려준다."""
        res = (
            await self._db.table("user_settings")
            .upsert(
                {"user_id": user_id, **data, "updated_at": datetime.now(timezone.utc).isoformat()},
                on_conflict="user_id",
            )
            .execute()
        )
        row = res.data[0] if res.data else {**USER_SETTINGS_DEFAULTS, **data}
        return {k: row[k] for k in USER_SETTINGS_DEFAULTS}

    async def get_settings_for_users(self, *, user_ids: list[str]) -> dict[str, dict]:
        """스케줄러 전용 — 여러 사용자의 알림 설정 {user_id: 설정}. 행이 없는 사용자도 기본값으로 채운다."""
        ids = sorted(set(user_ids))
        rows: dict[str, dict] = {}
        for i in range(0, len(ids), _IN_CHUNK):
            chunk = ids[i:i + _IN_CHUNK]
            res = (
                await self._db.table("user_settings")
                .select("user_id, briefing_lead_min, recovery_auto")
                .in_("user_id", chunk)
                .limit(len(chunk))
                .execute()
            )
            rows.update({r["user_id"]: r for r in res.data})
        return {
            uid: {k: rows[uid][k] if uid in rows else v for k, v in USER_SETTINGS_DEFAULTS.items()}
            for uid in ids
        }

    # ── AI 장기 기억 (LTM) & 약어 사전 ─────────────────────────
    async def get_user_ltm(self, *, user_id: str) -> dict:
        res = (
            await self._db.table("user_ltm")
            .select("memory_json")
            .eq("user_id", user_id)
            .execute()
        )
        return res.data[0]["memory_json"] if res.data else {}

    async def upsert_user_ltm(self, *, user_id: str, memory_json: dict) -> None:
        await (
            self._db.table("user_ltm")
            .upsert({"user_id": user_id, "memory_json": memory_json}, on_conflict="user_id")
            .execute()
        )

    async def get_user_glossary(self, *, user_id: str) -> list[dict]:
        res = (
            await self._db.table("user_glossary")
            .select("category, code, meaning")
            .eq("user_id", user_id)
            .execute()
        )
        return res.data

    async def upsert_glossary_terms(self, *, user_id: str, terms: list[dict]) -> None:
        if not terms:
            return
        # 같은 배치에 동일 code가 두 번 있으면 PostgreSQL upsert가 배치 전체를 거부함
        # ("ON CONFLICT DO UPDATE command cannot affect row a second time") → code 기준 마지막 값만 유지
        by_code = {t["code"]: t for t in terms}
        insert_data = [
            {"user_id": user_id, "category": t["category"], "code": t["code"], "meaning": t["meaning"]}
            for t in by_code.values()
        ]
        # 이슈 #12 수정: 공백 없는 on_conflict 컬럼 목록
        await (
            self._db.table("user_glossary")
            .upsert(insert_data, on_conflict="user_id,code")
            .execute()
        )

    # ── 행복 보고서 아카이브 ──────────────────────────────────────
    async def get_rated_records_between(self, *, user_id: str, start: str, end: str) -> list[dict]:
        """주 단위 행복 리포트용 — start~end(YYYY-MM-DD, 양 끝 포함) 별점 있는 레코드.

        select는 get_report_data와 같다(프롬프트 재료·레이더 버킷 히든 필드). 한 주 기록이라 하드 상한이면 충분하다.
        """
        res = (
            await self._db.table(self._TABLE)
            .select(
                "title, category, duration, rating, date, hour, with_who, rating_note, "
                "achievement, physical_status, expense_context"
            )
            .eq("user_id", user_id)
            .gte("date", start)
            .lte("date", end)
            .filter("rating", "not.is", "null")
            .order("date")
            .order("hour")
            .limit(self._hard_limit)
            .execute()
        )
        if len(res.data) == self._hard_limit:
            logger.warning("get_rated_records_between 하드 상한 도달(%d) | user_id=%s %s~%s", self._hard_limit, user_id, start, end)
        return res.data

    async def get_week_happiness_report(self, *, user_id: str, week_start: str) -> dict | None:
        """그 주(week_start = 월요일)의 주 단위 리포트 중 가장 최근 것 (없으면 None).

        key_insights.scope = "week"인 행만 — 예전 '최근 별점 30건' 리포트는 한 주 기록이 아니라 제외한다.
        """
        res = (
            await self._db.table("happiness_reports")
            .select("report_content, key_insights, created_at")
            .eq("user_id", user_id)
            .eq("week_start_date", week_start)
            .filter("key_insights->>scope", "eq", "week")
            .order("created_at", desc=True)
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None

    async def insert_happiness_report(self, *, data: dict) -> None:
        await self._db.table("happiness_reports").insert(data).execute()

    async def get_latest_happiness_report(self, *, user_id: str) -> dict | None:
        """가장 최근에 생성한 행복 보고서 1건 (없으면 None).

        같은 테이블에 일일 raw log 행을 쓰는 경로(scheduler.compile_daily_raw_log)가 있어
        보고서 본문이 있는 행만 조회한다.
        """
        res = (
            await self._db.table("happiness_reports")
            .select("report_content, key_insights, created_at")
            .eq("user_id", user_id)
            .filter("report_content", "not.is", "null")
            .neq("report_content", "")
            .order("created_at", desc=True)
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None

    # ── 이동 수단 선호도 학습 ─────────────────────────────────────
    async def log_transport_choice(self, *, user_id: str, mode: str) -> None:
        """이동 수단 선택 이력 저장 (walk / transit / drive)."""
        await (
            self._db.table("transport_logs")
            .insert({"user_id": user_id, "transport_mode": mode})
            .execute()
        )

    async def get_transport_history(self, *, user_id: str, sample_size: int = 10) -> list[str]:
        """최근 N건 이동 수단 선택 이력을 오래된 순으로 반환."""
        res = (
            await self._db.table("transport_logs")
            .select("transport_mode")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(sample_size)
            .execute()
        )
        return [row["transport_mode"] for row in res.data]

    async def get_transport_preference(self, *, user_id: str, sample_size: int = 10) -> str | None:
        """최근 N건 선택 기록에서 70% 이상인 수단 반환. 미달 시 None."""
        res = (
            await self._db.table("transport_logs")
            .select("transport_mode")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(sample_size)
            .execute()
        )
        if not res.data:
            return None

        from collections import Counter
        counts = Counter(row["transport_mode"] for row in res.data)
        total = len(res.data)
        top_mode, top_count = counts.most_common(1)[0]
        return top_mode if top_count / total >= 0.7 else None

    # ── 이동 시간 캐시 (travel_time_cache — 사용자와 무관한 좌표 쌍 공용이라 user_id 없음) ──
    async def get_travel_times(self, *, route_key: str) -> dict | None:
        """유효 기간이 남은 수단별 이동 시간 {walk, transit, drive}. 없거나 지났으면 None."""
        res = (
            await self._db.table("travel_time_cache")
            .select("modes")
            .eq("route_key", route_key)
            .gt("expires_at", datetime.now(timezone.utc).isoformat())
            .execute()
        )
        return res.data[0]["modes"] if res.data else None

    async def upsert_travel_times(self, *, route_key: str, modes: dict, expires_at: datetime) -> None:
        await (
            self._db.table("travel_time_cache")
            .upsert(
                {"route_key": route_key, "modes": modes, "expires_at": expires_at.isoformat()},
                on_conflict="route_key",
            )
            .execute()
        )

    # ── Bulk 재배열 (N+1 방지) ──────────────────────────────────
    async def bulk_resequence(
        self,
        *,
        user_id: str,
        items: list[dict],
    ) -> tuple[int, list[str]]:
        """일정 순서를 단일 upsert 쿼리로 일괄 업데이트.

        N+1 문제 해결:
            기존: for item in items: await update(...)  →  N회 쿼리
            수정: 사전 소유권 검증(1회) + bulk upsert(1회)  →  총 2회 고정

        IDOR 방어 전략:
            upsert는 .eq('user_id', ...)  체이닝이 불가하므로
            Step 1에서 payload의 모든 id가 user_id 소유인지 사전 검증.
            Step 2에서 각 레코드에 user_id를 포함하여 DB RLS와 이중 방어.

        Args:
            user_id: 요청자 UUID (IDOR 방어 기준)
            items:   [{"id": "uuid", "hour": 9.5}, ...] 형태의 재배열 데이터

        Returns:
            (updated_count, unauthorized_ids)
            unauthorized_ids가 비어있지 않으면 타인 레코드 접근 시도를 의미.
        """
        if not items:
            return 0, []

        incoming_ids = [item["id"] for item in items if item.get("id")]
        if not incoming_ids:
            return 0, []

        # Step 1: 소유권 사전 검증 (1회 쿼리) ─────────────────────
        # payload의 id 중 user_id 소유가 아닌 것을 탐지
        res = (
            await self._db.table(self._TABLE)
            .select("id")
            .in_("id", incoming_ids)
            .eq("user_id", user_id)
            .execute()
        )
        owned_ids = {row["id"] for row in (res.data or [])}
        unauthorized_ids = [i for i in incoming_ids if i not in owned_ids]

        if unauthorized_ids:
            logger.warning(
                "bulk_resequence IDOR 차단 | user_id=%s unauthorized=%s",
                user_id, unauthorized_ids,
            )

        # 소유 확인된 항목만 upsert 대상으로 필터링
        valid_items = [item for item in items if item.get("id") in owned_ids]
        if not valid_items:
            return 0, unauthorized_ids

        # Step 2: 단일 bulk upsert (1회 쿼리) ─────────────────────
        upsert_data = [
            {
                "id":      item["id"],
                "hour":    float(item["hour"]),
                "user_id": user_id,  # RLS 이중 방어
            }
            for item in valid_items
            if item.get("hour") is not None
        ]

        upsert_res = (
            await self._db.table(self._TABLE)
            .upsert(upsert_data, on_conflict="id")
            .execute()
        )

        updated_count = len(upsert_res.data) if upsert_res.data else 0
        logger.info(
            "bulk_resequence 완료 | user_id=%s updated=%d unauthorized=%d",
            user_id, updated_count, len(unauthorized_ids),
        )
        return updated_count, unauthorized_ids

    # ── Killer Nudge: 다가오는 일정 조회 (배치 잡 전용) ──────────
    async def get_upcoming_schedules_for_nudge(
        self,
        *,
        date: str,
        hour_gte: float,
        hour_lt: float,
        page: int = 1000,
    ) -> list[dict]:
        """넛지 스케줄러 전용 — 지정 시간 범위 내 모든 유저의 일정 반환.

        user_id 필터 없음. 배치 잡 이외 호출 금지.
        반환 필드: 넛지 생성 및 연속 미팅 판단에 필요한 최소 컬럼.
        전체 유저 대상이라 행 수에 상한을 두지 않고 끝까지 페이지 조회한다 — 예전의 500행 상한은 사용자가 늘면
        시작이 늦은 일정(= 지금 넛지를 보내야 할 일정)부터 조용히 잘랐다. page는 PostgREST max_rows(기본 1000) 이하로 둔다.
        """
        rows: dict[str, dict] = {}  # id로 모은다 — 조회 도중 행이 끼어들어 쪽이 밀려도 같은 일정이 두 번 나오지 않게
        start = 0
        while True:
            res = (
                await self._db.table(self._TABLE)
                .select("id, user_id, title, date, hour, duration, location, with_who, category")
                .eq("date", date)
                .gte("hour", hour_gte)
                .lt("hour", hour_lt)
                .order("hour")
                .order("id")
                .range(start, start + page - 1)
                .execute()
            )
            batch = res.data or []
            rows.update({r["id"]: r for r in batch})
            if len(batch) < page:
                return list(rows.values())
            start += page

    # ── Nudges ───────────────────────────────────────────────────
    async def insert_nudge(
        self,
        *,
        user_id: str,
        nudge_type: str,
        content: str,
        schedule_id: str | None = None,
    ) -> dict:
        """넛지 저장. Returns: 삽입된 row."""
        res = (
            await self._db.table("nudges")
            .insert({
                "user_id":     user_id,
                "type":        nudge_type,
                "content":     content,
                "schedule_id": schedule_id,
            })
            .execute()
        )
        return res.data[0] if res.data else {}

    async def get_pending_nudges(self, *, user_id: str) -> list[dict]:
        """미읽음 넛지 목록 반환 (최신순, 최대 20건). 관련 일정은 schedule로 붙인다."""
        res = (
            await self._db.table("nudges")
            .select("id, type, content, schedule_id, created_at")
            .eq("user_id", user_id)
            .eq("is_read", False)
            .order("created_at", desc=True)
            .limit(20)
            .execute()
        )
        return await self._attach_nudge_schedules(user_id=user_id, rows=res.data)

    async def get_read_nudges(self, *, user_id: str, limit: int = 30) -> list[dict]:
        """읽은 넛지 기록 (최신순, 최대 limit건) — Home 넛지 '기록' 탭. 관련 일정은 schedule로 붙인다."""
        res = (
            await self._db.table("nudges")
            .select("id, type, content, schedule_id, created_at")
            .eq("user_id", user_id)
            .eq("is_read", True)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return await self._attach_nudge_schedules(user_id=user_id, rows=res.data)

    async def _attach_nudge_schedules(self, *, user_id: str, rows: list[dict]) -> list[dict]:
        """넛지마다 관련 일정의 제목·날짜·시작 시각을 schedule로 붙인다.

        일정은 한 번에 본인 것만 조회한다. 일정이 없거나 지워졌으면 None.
        """
        ids = sorted({str(r["schedule_id"]) for r in rows if r.get("schedule_id")})
        found: dict[str, dict] = {}
        if ids:
            res = (
                await self._db.table(self._TABLE)
                .select("id, title, date, hour")
                .eq("user_id", user_id)
                .in_("id", ids)
                .limit(len(ids))
                .execute()
            )
            found = {str(s["id"]): {"title": s["title"], "date": s["date"], "hour": s["hour"]} for s in res.data}
        return [{**r, "schedule": found.get(str(r.get("schedule_id")))} for r in rows]

    async def mark_nudge_read(self, *, user_id: str, nudge_id: str) -> int:
        """넛지 읽음 처리. Returns: 업데이트된 행 수 (0 = 없음/타인 소유)."""
        res = (
            await self._db.table("nudges")
            .update({"is_read": True})
            .eq("id", nudge_id)
            .eq("user_id", user_id)
            .execute()
        )
        return len(res.data) if res.data else 0

    # ── Push Subscriptions ───────────────────────────────────────
    async def upsert_push_subscription(
        self, *, user_id: str, endpoint: str, p256dh: str, auth: str
    ) -> None:
        """구독 저장. endpoint 충돌 시 갱신 (브라우저 키 갱신 대응)."""
        await (
            self._db.table("push_subscriptions")
            .upsert(
                {"user_id": user_id, "endpoint": endpoint, "p256dh": p256dh, "auth": auth},
                on_conflict="endpoint",
            )
            .execute()
        )

    async def get_push_subscriptions(self, *, user_id: str) -> list[dict]:
        """유저의 모든 구독 반환."""
        res = (
            await self._db.table("push_subscriptions")
            .select("endpoint, p256dh, auth")
            .eq("user_id", user_id)
            .execute()
        )
        return res.data

    async def delete_push_subscription(self, *, user_id: str, endpoint: str) -> None:
        """구독 삭제 (해제 요청 또는 410 Gone 수신 시). 본인 소유 레코드만 삭제 가능."""
        await (
            self._db.table("push_subscriptions")
            .delete()
            .eq("endpoint", endpoint)
            .eq("user_id", user_id)
            .execute()
        )

    # ── 야간 배치 전용 쿼리 ─────────────────────────────────────────
    async def get_active_users_for_date(self, *, date: str) -> list[str]:
        """지정 날짜에 일정 또는 재배치 기록이 있는 모든 user_id 반환.

        reflection_deltas + schedules 두 테이블을 병렬 조회하여 Python-side union.
        야간 배치 전용 — user_id 필터 없음.
        PostgREST max_rows(기본 1000)에서 응답이 조용히 잘리지 않도록 range로 끝까지 페이지 조회.
        """
        delta_ids, sched_ids = await asyncio.gather(
            self._user_ids_on_date("reflection_deltas", date),
            self._user_ids_on_date(self._TABLE, date),
        )
        return list(delta_ids | sched_ids)

    async def _user_ids_on_date(self, table: str, date: str, page: int = 1000) -> set[str]:
        user_ids: set[str] = set()
        start = 0
        while True:
            res = (
                await self._db.table(table)
                .select("user_id")
                .eq("date", date)
                .order("user_id")
                .range(start, start + page - 1)
                .execute()
            )
            rows = res.data or []
            user_ids.update(r["user_id"] for r in rows if r.get("user_id"))  # user_id NULL 행 제외
            if len(rows) < page:
                return user_ids
            start += page

    async def get_reflection_deltas_for_date(self, *, user_id: str, date: str) -> list[dict]:
        """특정 유저의 특정 날짜 reflection_deltas 전체 반환 (야간 배치용)."""
        res = (
            await self._db.table("reflection_deltas")
            .select(
                "schedule_id, schedule_title, category, "
                "actual_time_block, ideal_time_block, "
                "adjacent_before, adjacent_after, delta_type"
            )
            .eq("user_id", user_id)
            .eq("date", date)
            .execute()
        )
        return res.data

    # ── Reflection Delta (의미론적 재배치 학습) ─────────────────────
    async def insert_reflection_deltas(self, *, deltas: list[dict]) -> None:
        """시간대·맥락 기반 재배치 선호도 일괄 삽입 (schedules 불변)."""
        if not deltas:
            return
        await self._db.table("reflection_deltas").insert(deltas).execute()

    # ── Google Calendar 토큰 ─────────────────────────────────────
    async def save_google_tokens(
        self,
        *,
        user_id: str,
        access_token: str,
        refresh_token: str | None,
        token_expiry: str | None,
    ) -> None:
        """Google OAuth2 토큰 저장 (upsert)."""
        await (
            self._db.table("user_google_tokens")
            .upsert(
                {
                    "user_id":      user_id,
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "token_expiry": token_expiry,
                },
                on_conflict="user_id",
            )
            .execute()
        )

    async def get_google_tokens(self, *, user_id: str) -> dict | None:
        """Google OAuth2 토큰 조회. 없으면 None."""
        res = (
            await self._db.table("user_google_tokens")
            .select("access_token, refresh_token, token_expiry")
            .eq("user_id", user_id)
            .execute()
        )
        return res.data[0] if res.data else None

    async def delete_google_tokens(self, *, user_id: str) -> None:
        """Google Calendar 연동 해제."""
        await (
            self._db.table("user_google_tokens")
            .delete()
            .eq("user_id", user_id)
            .execute()
        )

    # ── 지식 그래프 근거 층 (RPC는 service_role 전용 — supabase/migrations/*_graph_evidence_layer.sql) ──
    async def project_graph_events(self, *, user_id: str, events: list[dict]) -> int:
        """일정 → 그래프 투영 (일정마다 노드 업서트 + 엣지 교체, 한 트랜잭션). Returns: 투영한 일정 수 — 본인 일정만 센다."""
        if not events:
            return 0
        return await self.call_rpc("graph_project_events", {"p_user_id": user_id, "p_events": events}) or 0

    async def get_connected_insights(
        self,
        *,
        user_id: str,
        node_type: str,
        keys: list[str],
        until: str | None = None,
        exclude_id: str | None = None,
    ) -> list[dict]:
        """개체 ← 일정 1-hop 집계 → [{key, label, events, rated, avg_rating, last_date}]."""
        if not keys:
            return []
        return await self.call_rpc("get_connected_insights", {
            "p_user_id": user_id, "p_node_type": node_type, "p_keys": keys,
            "p_until": until, "p_exclude": exclude_id,
        }) or []

    async def get_slot_evidence(self, *, user_id: str, categories: list[str]) -> list[dict]:
        """카테고리 × 시간대 별점 집계 → [{category, timeslot, rated, avg_rating}]."""
        if not categories:
            return []
        return await self.call_rpc("get_slot_evidence", {"p_user_id": user_id, "p_categories": categories}) or []

    async def get_graph_rows(self, *, user_id: str, page: int = 1000) -> list[dict]:
        """Graph 탭 원자료 — 사용자의 일정 → 개체 엣지 전체(첫 기록부터 지금까지)를 일정 별점·날짜, 개체 노드와 함께 읽는다.

        graph_edges에는 user_id가 없어 source(event 노드)의 user_id로 거른다(!inner 조인).
        PostgREST max_rows(기본 1000)에 조용히 잘리지 않도록 PK 순서로 끝까지 페이지 조회한다.
        """
        # ponytail: 엣지 1000개당 왕복 1회 — 사용자당 수만 개를 넘으면 SQL 집계 RPC로 승격
        rows: list[dict] = []
        start = 0
        while True:
            res = await (
                self._db.table("graph_edges")
                .select(
                    "relation, "
                    "event:graph_nodes!graph_edges_source_id_fkey!inner(id, schedule:schedules(rating, date)), "
                    "entity:graph_nodes!graph_edges_target_id_fkey(id, node_type, key, label)"
                )
                .eq("event.user_id", user_id)
                .order("source_id")
                .order("relation")
                .order("target_id")
                .range(start, start + page - 1)
                .execute()
            )
            batch = res.data or []
            rows += batch
            if len(batch) < page:
                return rows
            start += page

    # ── Supabase RPC ─────────────────────────────────────────────
    async def call_rpc(self, fn_name: str, params: dict[str, Any]) -> Any:
        res = await self._db.rpc(fn_name, params).execute()
        logger.debug("RPC %s 완료 | params=%s", fn_name, params)
        return res.data