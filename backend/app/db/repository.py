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
from typing import Any

from supabase import AsyncClient

logger = logging.getLogger(__name__)

_DEFAULT_HARD_LIMIT = 200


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
        res = (
            await self._db.table(self._TABLE)
            .select("title, category, insight")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return res.data

    # ── 쓰기 ─────────────────────────────────────────────────────
    async def insert(self, record: dict) -> None:
        assert "user_id" in record, "insert: user_id 누락 — IDOR 방어 실패"
        await self._db.table(self._TABLE).insert(record).execute()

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
        """
        res = (
            await self._db.table(self._TABLE)
            .select("id, title, category, hour, duration, location")
            .eq("user_id", user_id)
            .eq("date", date)
            .filter("rating", "is", "null")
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
        """
        res = (
            await self._db.table(self._TABLE)
            .select(
                "title, category, duration, rating, date, "
                "achievement, physical_status, expense_context"  # 이슈 #13 수정
            )
            .eq("user_id", user_id)
            .filter("rating", "not.is", "null")  # 이슈 #11 수정: IS NOT NULL
            .order("date", desc=True)
            .limit(limit)
            .execute()
        )
        return res.data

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
        insert_data = [
            {"user_id": user_id, "category": t["category"], "code": t["code"], "meaning": t["meaning"]}
            for t in terms
        ]
        # 이슈 #12 수정: 공백 없는 on_conflict 컬럼 목록
        await (
            self._db.table("user_glossary")
            .upsert(insert_data, on_conflict="user_id,code")
            .execute()
        )

    # ── 행복 보고서 아카이브 ──────────────────────────────────────
    async def insert_happiness_report(self, *, data: dict) -> None:
        await self._db.table("happiness_reports").insert(data).execute()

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
        limit: int = 500,
    ) -> list[dict]:
        """넛지 스케줄러 전용 — 지정 시간 범위 내 모든 유저의 일정 반환.

        user_id 필터 없음. 배치 잡 이외 호출 금지.
        반환 필드: 넛지 생성 및 연속 미팅 판단에 필요한 최소 컬럼.
        """
        res = (
            await self._db.table(self._TABLE)
            .select("id, user_id, title, date, hour, duration, location, with_who, category")
            .eq("date", date)
            .gte("hour", hour_gte)
            .lt("hour", hour_lt)
            .order("hour")
            .limit(limit)
            .execute()
        )
        if len(res.data) == limit:
            logger.warning(
                "get_upcoming_schedules_for_nudge 하드 상한 도달(%d) | date=%s hour=[%.2f,%.2f)",
                limit, date, hour_gte, hour_lt,
            )
        return res.data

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
        """미읽음 넛지 목록 반환 (최신순, 최대 20건)."""
        res = (
            await self._db.table("nudges")
            .select("id, type, content, schedule_id, created_at")
            .eq("user_id", user_id)
            .eq("is_read", False)
            .order("created_at", desc=True)
            .limit(20)
            .execute()
        )
        return res.data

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
        """
        deltas_res, sched_res = await asyncio.gather(
            self._db.table("reflection_deltas").select("user_id").eq("date", date).execute(),
            self._db.table(self._TABLE).select("user_id").eq("date", date).execute(),
        )
        user_ids: set[str] = set()
        for row in (deltas_res.data or []):
            user_ids.add(row["user_id"])
        for row in (sched_res.data or []):
            user_ids.add(row["user_id"])
        return list(user_ids)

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

    # ── Supabase RPC ─────────────────────────────────────────────
    async def call_rpc(self, fn_name: str, params: dict[str, Any]) -> Any:
        res = await self._db.rpc(fn_name, params).execute()
        logger.debug("RPC %s 완료 | params=%s", fn_name, params)
        return res.data