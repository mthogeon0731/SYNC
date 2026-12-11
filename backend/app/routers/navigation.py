"""네비게이션 API — Mobility Engine 기반 이동 시간 계산 + 선호도 학습."""
from __future__ import annotations

import logging
from typing import Annotated, Literal

from cachetools import TTLCache
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from app.core.auth import CurrentUserDep
from app.core.config import get_settings
from app.core.deps import HttpDep, RepoDep
from app.core.limits import user_budget, within_budget
from app.db.repository import ScheduleRepository
from app.services.mobility_engine import Coords, build_mobility_plan

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/navigation")


# 좌표 범위 — NaN·무한대·범위 밖 값이 Tmap 호출과 공용 캐시 키로 들어가지 않게
_Lat = Annotated[float, Field(ge=-90, le=90)]
_Lng = Annotated[float, Field(ge=-180, le=180)]
# Tmap 호출(요청당 최대 3회)의 사용자 기준 한도 — 임의 좌표로 쿼터를 태우지 못하게 (일일 상한은 settings.rate_limit_tmap_daily)
_NAV_PER_MIN = 60
# 기기 위치에서 출발하는 경로는 캐시가 없어 요청마다 Tmap을 부른다 → 라우트 진입에서 센다
_TMAP_BUDGET = Depends(user_budget("tmap", "nav", _NAV_PER_MIN))
# 사용자별 이동 수단 이력 캐시 — 화면 하나가 이웃 일정 쌍 수만큼 /between을 부르고, 그때마다 같은 이력을 DB에서 다시 읽었다.
# 수단을 새로 고르면(/log) 그 사용자 것만 지운다 (프로세스 메모리 — 다른 프로세스에서는 최대 60초 늦게 반영)
_HISTORY_CACHE: TTLCache[str, list[str]] = TTLCache(maxsize=5_000, ttl=60)


async def _transport_history(repo: ScheduleRepository, user_id: str) -> list[str]:
    history = _HISTORY_CACHE.get(user_id)
    if history is None:
        history = _HISTORY_CACHE[user_id] = await repo.get_transport_history(user_id=user_id)
    return history


class NavigationRequest(BaseModel):
    origin_lat: _Lat
    origin_lng: _Lng
    dest_lat:   _Lat
    dest_lng:   _Lng


class BetweenRequest(BaseModel):
    """두 고정 좌표 간 이동 시간 — 타임라인 이동 블록용."""
    from_lat: _Lat
    from_lng: _Lng
    to_lat:   _Lat
    to_lng:   _Lng


class TransportLogRequest(BaseModel):
    mode: Literal["walk", "transit", "drive"]


@router.post("", status_code=status.HTTP_200_OK, dependencies=[_TMAP_BUDGET])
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

    history = await _transport_history(repo, user_id)

    # 출발지가 기기 GPS라 캐시를 쓰지 않는다 — 기기 좌표는 Tmap 계산에만 쓰고 DB·로그에 남기지 않는다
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

    history = await _transport_history(repo, user_id)

    plan = await build_mobility_plan(
        http,
        origin=Coords(lat=req.from_lat, lng=req.from_lng),
        destination=Coords(lat=req.to_lat, lng=req.to_lng),
        tmap_api_key=cfg.tmap_api_key,
        mode_history=history,
        cache=repo,
        # 화면을 열 때마다 이웃 일정 쌍 수만큼 불리는 경로다 — 캐시에 있으면 세지 않고, Tmap을 실제로 부를 때만 한도를 쓴다
        may_fetch=lambda: within_budget(user_id, "tmap", "nav", _NAV_PER_MIN),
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
        _HISTORY_CACHE.pop(user_id, None)
    except Exception:
        logger.exception("이동 수단 로그 저장 실패 | user_id=%s mode=%s", user_id, req.mode)
    return {"message": "기록 완료"}
