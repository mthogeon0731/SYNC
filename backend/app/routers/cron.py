"""야간 배치 엔드포인트 (Cron Job 전용).

보안: X-Cron-Secret 헤더 검증 — 외부 스케줄러(Vercel Cron, GitHub Actions 등)에서 호출.
타임존: KST(UTC+9) 기준 전날 날짜를 계산하여 해당 일의 모든 유저를 순회.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Header, HTTPException, status

from app.core.config import get_settings
from app.core.deps import OpenAIDep, RepoDep
from app.services.ai import distill_daily_batch

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/cron")

_KST = timezone(timedelta(hours=9))


def _verify_cron_secret(secret: str | None) -> None:
    """X-Cron-Secret 헤더 검증. 미설정 환경에서는 모든 요청 차단."""
    cfg = get_settings()
    expected = cfg.cron_secret
    if not expected or not secret or secret != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Cron-Secret",
        )


@router.post(
    "/distill-ltm",
    status_code=status.HTTP_200_OK,
    summary="야간 LTM 증류 배치",
)
async def nightly_distill_ltm(
    repo: RepoDep,
    openai: OpenAIDep,
    x_cron_secret: str | None = Header(default=None),
) -> dict:
    """KST 기준 전날 데이터를 가진 모든 유저의 LTM/Glossary를 야간 증류.

    처리 흐름:
    1. X-Cron-Secret 검증
    2. KST 기준 어제 날짜 계산
    3. 해당 날짜 활성 유저 목록 조회 (schedules ∪ reflection_deltas)
    4. 유저별 순회 — 한 유저 실패가 다른 유저에 전파되지 않도록 독립 예외 처리
    5. 처리 결과 요약 반환
    """
    _verify_cron_secret(x_cron_secret)

    yesterday = (datetime.now(_KST) - timedelta(days=1)).strftime("%Y-%m-%d")

    try:
        user_ids = await repo.get_active_users_for_date(date=yesterday)
    except Exception:
        logger.exception("야간 배치 — 활성 유저 조회 실패 | date=%s", yesterday)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="활성 유저 목록 조회에 실패했습니다.",
        )

    if not user_ids:
        logger.info("야간 배치 — 대상 유저 없음 | date=%s", yesterday)
        return {"date": yesterday, "total_users": 0, "success": 0, "failed": 0, "skipped": 0}

    logger.info("야간 배치 시작 | date=%s total_users=%d", yesterday, len(user_ids))

    success = failed = skipped = 0

    for user_id in user_ids:
        try:
            schedules, deltas = await asyncio.gather(
                repo.list_by_date(user_id=user_id, date=yesterday),
                repo.get_reflection_deltas_for_date(user_id=user_id, date=yesterday),
            )

            if not schedules and not deltas:
                skipped += 1
                continue

            await distill_daily_batch(
                openai=openai,
                repo=repo,
                user_id=user_id,
                date=yesterday,
                schedules=schedules,
                deltas=deltas,
            )
            success += 1

        except Exception:
            logger.exception("야간 배치 — 유저 증류 실패 | user_id=%s date=%s", user_id, yesterday)
            failed += 1

    logger.info(
        "야간 배치 완료 | date=%s total=%d success=%d failed=%d skipped=%d",
        yesterday, len(user_ids), success, failed, skipped,
    )

    return {
        "date":        yesterday,
        "total_users": len(user_ids),
        "success":     success,
        "failed":      failed,
        "skipped":     skipped,
    }
