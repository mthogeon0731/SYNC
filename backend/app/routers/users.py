"""유저 초기화·알림 설정 라우터.

- /init: 회원가입 직후 호출하여 기본 LTM을 세팅한다. 이미 초기화된 유저는 idempotent하게 처리(중복 insert 없음).
- /settings: 미팅 준비 브리핑 시점과 회복 휴식 자동 추가 설정 (Settings 탭). 저장한 적이 없으면 기본값.
- DELETE /me: 계정 삭제 (앱 설정 → 계정 삭제, App Store 5.1.1(v)). 본인 데이터와 auth 사용자를 지운다.
"""
from __future__ import annotations

import logging
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, model_validator
from supabase_auth.errors import AuthApiError

from app.core.auth import CurrentUserDep
from app.core.deps import RepoDep, SupabaseDep

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/users", tags=["users"])


@router.post("/init", status_code=200)
async def init_user(user_id: CurrentUserDep, db: SupabaseDep) -> dict:
    """회원가입 직후 기초 LTM 초기화.

    - 이미 존재하면 {"status": "already_initialized"} 반환 (멱등)
    - 신규 유저면 빈 LTM row 삽입 후 {"status": "initialized"} 반환
    """
    res = await db.table("user_ltm").select("user_id").eq("user_id", user_id).execute()

    if res.data:
        return {"status": "already_initialized"}

    await db.table("user_ltm").insert({
        "user_id":     user_id,
        "memory_json": {"insights": [], "patterns": {}},
    }).execute()

    return {"status": "initialized"}


# ── 계정 삭제 ─────────────────────────────────────────────────────
# auth.users FK가 없어 직접 지워야 하는 테이블. 나머지(user_ltm·user_settings·user_glossary·user_google_tokens·
# happiness_reports·reflection_deltas·graph_nodes → graph_edges)는 auth 사용자를 지울 때 ON DELETE CASCADE로 지워진다.
_NO_FK_TABLES = ("nudges", "transport_logs", "push_subscriptions", "schedules")


@router.delete("/me", status_code=200)
async def delete_me(user_id: CurrentUserDep, db: SupabaseDep) -> dict:
    """계정 삭제 — 되돌릴 수 없다. FK 없는 테이블을 먼저 지우고 auth 사용자를 마지막에 지운다(service role).

    중간에 실패하면 500을 돌려주고, 다시 부르면 남은 것부터 이어서 지운다.
    auth 사용자가 이미 없으면(앞선 호출의 응답만 유실) 성공으로 본다.
    """
    try:
        for table in _NO_FK_TABLES:
            await db.table(table).delete().eq("user_id", user_id).execute()
        try:
            await db.auth.admin.delete_user(user_id)
        except AuthApiError as exc:
            if exc.status != 404:
                raise
    except Exception:
        logger.exception("계정 삭제 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="계정을 삭제하지 못했습니다. 잠시 뒤 다시 시도해 주세요.")
    logger.info("계정 삭제 완료 | user_id=%s", user_id)
    return {"status": "deleted"}


# ── 알림 설정 ─────────────────────────────────────────────────────
class UserSettings(BaseModel):
    briefing_lead_min: Literal[10, 15, 30]  # 미팅 준비 브리핑을 미팅 몇 분 전에 보낼지
    recovery_auto: bool                     # 연속 일정 뒤 15분 회복 휴식을 캘린더에 자동으로 넣을지


class UserSettingsPatch(BaseModel):
    """바꿀 칸만 보낸다."""
    briefing_lead_min: Optional[Literal[10, 15, 30]] = None
    recovery_auto: Optional[bool] = None

    @model_validator(mode="after")
    def _not_empty(self) -> "UserSettingsPatch":
        if self.briefing_lead_min is None and self.recovery_auto is None:
            raise ValueError("바꿀 설정이 없습니다.")
        return self


@router.get("/settings", response_model=UserSettings)
async def get_settings(repo: RepoDep, user_id: CurrentUserDep) -> UserSettings:
    """알림 설정 — 저장한 적이 없으면 기본값(브리핑 15분 전 · 회복 휴식 자동 추가 켜짐)."""
    try:
        return UserSettings(**await repo.get_user_settings(user_id=user_id))
    except Exception:
        logger.exception("알림 설정 조회 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="설정을 불러오지 못했습니다.")


@router.patch("/settings", response_model=UserSettings)
async def update_settings(body: UserSettingsPatch, repo: RepoDep, user_id: CurrentUserDep) -> UserSettings:
    """보낸 칸만 바꾼다 — 지금 값(없으면 기본값)과 합쳐 저장하고 전체 설정을 돌려준다."""
    try:
        current = await repo.get_user_settings(user_id=user_id)
        merged = {**current, **body.model_dump(exclude_none=True)}
        return UserSettings(**await repo.upsert_user_settings(user_id=user_id, data=merged))
    except Exception:
        logger.exception("알림 설정 저장 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="설정을 저장하지 못했습니다.")
