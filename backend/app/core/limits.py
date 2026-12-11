"""사용자별 사용 한도 — OpenAI·Tmap처럼 비용이 드는 동작에 인증 뒤(검증된 user_id 기준)로 건다.

미들웨어의 IP 기준 한도는 계정 하나로 IP를 바꿔 가며 부르는 남용을 막지 못한다.
여기서는 분당 한도(동작별)와 일일 한도(종류별)를 사용자 단위로 센다. 미들웨어와 같은 limiter를 쓴다.
"""
from __future__ import annotations

from typing import Awaitable, Callable, Literal

from fastapi import HTTPException, status

from app.core.auth import CurrentUserDep
from app.core.config import get_settings
from app.core.middleware import limiter

_DAY_SEC = 86_400
_ERR_BUDGET = "요청이 너무 많습니다. 잠시 후 다시 시도해주세요."

Kind = Literal["ai", "tmap"]


async def within_budget(user_id: str, kind: Kind, bucket: str, per_minute: int) -> bool:
    """사용자의 분당 한도(bucket)와 일일 한도(kind) 안이면 True — 호출할 때마다 한 번씩 센다."""
    cfg = get_settings()
    per_day = cfg.rate_limit_ai_daily if kind == "ai" else cfg.rate_limit_tmap_daily
    who = f"user:{user_id}"
    return (
        await limiter.is_allowed(who, bucket, per_minute, cfg.rate_limit_window_sec)
        and await limiter.is_allowed(who, f"{kind}-day", per_day, _DAY_SEC)
    )


def user_budget(kind: Kind, bucket: str, per_minute: int) -> Callable[..., Awaitable[None]]:
    """라우트 의존성 — 한도를 넘으면 429. 예: dependencies=[Depends(user_budget("ai", "report", 3))]"""

    async def _check(user_id: CurrentUserDep) -> None:
        if not await within_budget(user_id, kind, bucket, per_minute):
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                detail=_ERR_BUDGET,
                headers={"Retry-After": str(get_settings().rate_limit_window_sec)},
            )

    return _check
