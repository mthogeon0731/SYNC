"""네비게이션 API — Mobility Engine 기반 이동 시간 계산 + 선호도 학습."""
from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, status
from pydantic import BaseModel

from app.core.auth import CurrentUserDep
from app.core.config import get_settings
from app.core.deps import HttpDep, RepoDep
from app.services.mobility_engine import Coords, build_mobility_plan

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/navigation")


class NavigationRequest(BaseModel):
    origin_lat: float
    origin_lng: float
    dest_lat:   float
    dest_lng:   float


class BetweenRequest(BaseModel):
    """두 고정 좌표 간 이동 시간 — 타임라인 이동 블록용."""
    from_lat: float
    from_lng: float
    to_lat:   float
    to_lng:   float


class TransportLogRequest(BaseModel):
    mode: Literal["walk", "transit", "drive"]


@router.post("", status_code=status.HTTP_200_OK)
async def get_navigation(
    req: NavigationRequest,
    repo: RepoDep,
    http: HttpDep,
    user_id: CurrentUserDep,
):
    """현재 위치 → 목적지 3중 경로 계산 + 사용자 선호 수단 반환.

    Tmap API 미설정 시 null 응답 (기능 비활성화 상태로 graceful 처리).
    """
    cfg = get_settings()

    if not cfg.tmap_api_key:
        return {"walking": None, "transit": None, "driving": None, "preferred_mode": None}

    history = await repo.get_transport_history(user_id=user_id)

    plan = await build_mobility_plan(
        http,
        origin=Coords(lat=req.origin_lat, lng=req.origin_lng),
        destination=Coords(lat=req.dest_lat, lng=req.dest_lng),
        tmap_api_key=cfg.tmap_api_key,
        mode_history=history,
    )

    card_map = {c.mode: c for c in plan.cards}
    walk  = card_map.get("walk")
    trans = card_map.get("transit")
    drive = card_map.get("drive")

    return {
        "walking":  {"minutes": walk.minutes,  "meters": walk.meters}           if walk  else None,
        "transit":  {"minutes": trans.minutes, "summary": trans.summary}         if trans else None,
        "driving":  {"minutes": drive.minutes, "meters": drive.meters}           if drive else None,
        "preferred_mode": plan.preferred_mode,
    }


@router.post("/between", status_code=status.HTTP_200_OK)
async def get_navigation_between(
    req: BetweenRequest,
    repo: RepoDep,
    http: HttpDep,
    user_id: CurrentUserDep,
):
    """두 고정 좌표 간 이동 시간 — GPS 없이 좌표 직접 지정.

    타임라인 이동 블록용: 이전 일정 위치 → 다음 일정 위치.
    사용자 선호 이동수단(70% 임계치 기반)에 해당하는 단일 RouteCard를 반환.
    Tmap 미설정 시 null 응답.
    """
    cfg = get_settings()
    if not cfg.tmap_api_key:
        return {"preferred_mode": None, "minutes": None, "label": None, "icon": None}

    history = await repo.get_transport_history(user_id=user_id)

    plan = await build_mobility_plan(
        http,
        origin=Coords(lat=req.from_lat, lng=req.from_lng),
        destination=Coords(lat=req.to_lat, lng=req.to_lng),
        tmap_api_key=cfg.tmap_api_key,
        mode_history=history,
    )

    # preferred card → 없으면 가장 빠른 카드
    preferred = plan.preferred_mode
    card = next(
        (c for c in plan.cards if c.mode == preferred),
        plan.cards[0] if plan.cards else None,
    )
    if not card:
        return {"preferred_mode": None, "minutes": None, "label": None, "icon": None}

    return {
        "preferred_mode": card.mode,
        "minutes":        card.minutes,
        "label":          card.label,   # "도보" | "대중교통" | "자차"
        "icon":           card.icon,    # "🚶" | "🚇" | "🚗"
    }


@router.post("/log", status_code=status.HTTP_201_CREATED)
async def log_transport_choice(
    req: TransportLogRequest,
    repo: RepoDep,
    user_id: CurrentUserDep,
):
    """사용자의 이동 수단 선택을 기록. 70% 임계치 도달 시 preferred_mode로 승격."""
    try:
        await repo.log_transport_choice(user_id=user_id, mode=req.mode)
    except Exception:
        logger.exception("이동 수단 로그 저장 실패 | user_id=%s mode=%s", user_id, req.mode)
    return {"message": "기록 완료"}
