"""Nudges API — 미팅 준비 넛지 조회 및 읽음 처리."""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, status

from app.core.auth import CurrentUserDep
from app.core.deps import RepoDep

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/nudges")

_ERR_NOT_FOUND = "넛지를 찾을 수 없거나 접근 권한이 없습니다."
_ERR_INTERNAL  = "서버 내부 오류가 발생했습니다."


@router.get("", status_code=status.HTTP_200_OK)
async def get_nudges(repo: RepoDep, user_id: CurrentUserDep):
    """미읽음 넛지 목록 반환 (최신순 최대 20건, 관련 일정 schedule 포함)."""
    try:
        return await repo.get_pending_nudges(user_id=user_id)
    except Exception:
        logger.exception("넛지 조회 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_INTERNAL)


@router.get("/history", status_code=status.HTTP_200_OK)
async def get_nudge_history(repo: RepoDep, user_id: CurrentUserDep):
    """읽은 넛지 기록 (최신순 최대 30건, 관련 일정 schedule 포함) — Home 넛지 '기록' 탭."""
    try:
        return await repo.get_read_nudges(user_id=user_id)
    except Exception:
        logger.exception("넛지 기록 조회 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_INTERNAL)


@router.patch("/{nudge_id}/read", status_code=status.HTTP_200_OK)
async def mark_nudge_read(nudge_id: str, repo: RepoDep, user_id: CurrentUserDep):
    """넛지 읽음 처리 — 본인 소유 레코드만 처리 가능."""
    try:
        updated = await repo.mark_nudge_read(user_id=user_id, nudge_id=nudge_id)
    except Exception:
        logger.exception("넛지 읽음 처리 실패 | nudge_id=%s user_id=%s", nudge_id, user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_INTERNAL)

    if updated == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=_ERR_NOT_FOUND)

    return {"message": "읽음 처리 완료"}
