"""지식 그래프 조회 API — 로그인한 사용자의 사람·장소·활동·시간대 노드와 만족도 통계(Graph 탭).

그래프 테이블은 anon·authenticated 권한을 회수해 두었으므로 프론트는 이 API(service_role)로만 읽는다.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, status

from app.core.auth import CurrentUserDep
from app.core.deps import RepoDep
from app.services.graph import build_graph

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

_ERR_INTERNAL = "서버 내부 오류가 발생했습니다. 잠시 후 다시 시도해주세요."


@router.get("/graph")
async def get_graph(repo: RepoDep, user_id: CurrentUserDep) -> dict:
    """본인 지식 그래프 → {summary, nodes, links}. user_id는 JWT에서만 얻는다(다른 사용자를 지정할 경로가 없다)."""
    try:
        return build_graph(await repo.get_graph_rows(user_id=user_id))
    except Exception:
        logger.exception("지식 그래프 조회 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_INTERNAL)
