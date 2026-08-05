"""유저 초기화 라우터.

회원가입 직후 호출하여 기본 LTM을 세팅한다.
이미 초기화된 유저는 idempotent하게 처리(중복 insert 없음).
"""
from __future__ import annotations

from fastapi import APIRouter

from app.core.auth import CurrentUserDep
from app.core.deps import SupabaseDep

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
