"""야간 배치 엔드포인트 (Cron Job 전용).

보안: X-Cron-Secret 헤더 검증 — 외부 스케줄러(Vercel Cron, GitHub Actions 등)에서 호출.
타임존: KST(UTC+9) 기준 전날 날짜를 계산하여 해당 일의 모든 유저를 순회.

주의(운영): scheduler_worker.py의 02:00 KST 잡과 같은 함수(core.scheduler.run_nightly_distill)를 부른다.
  - 처리한 날짜를 기록하지 않아(멱등성 표식 없음) 두 경로를 함께 운용하거나 외부 cron이 재시도하면
    같은 날짜가 이중 증류된다. 운영에서는 둘 중 하나만 사용한다.
  - 외부 cron으로 운용한다면 실행 시각도 02:00 KST로 맞춘다(resequence.py의 지난 날짜 즉시 증류 기준).
"""
from __future__ import annotations

import hmac
import logging

from fastapi import APIRouter, Header, HTTPException, status

from app.core.config import get_settings
from app.core.deps import OpenAIDep, RepoDep
from app.core.scheduler import run_nightly_distill

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/cron")


def _verify_cron_secret(secret: str | None) -> None:
    """X-Cron-Secret 헤더 검증. 미설정 환경에서는 모든 요청 차단."""
    cfg = get_settings()
    expected = cfg.cron_secret
    # 상수 시간 비교 — 응답 시간 차이로 비밀값을 한 글자씩 좁히지 못하게
    if not expected or not secret or not hmac.compare_digest(secret.encode(), expected.encode()):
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
    2. 전날(KST) 활성 유저를 사용자 단위로 증류 (core.scheduler.run_nightly_distill — 한 유저의 실패는 그 유저만 failed)
    3. 처리 결과 요약 반환 {date, total_users, success, failed, skipped}
    """
    _verify_cron_secret(x_cron_secret)

    try:
        return await run_nightly_distill(repo, openai)
    except Exception:
        logger.exception("야간 배치 — 활성 유저 조회 실패")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="활성 유저 목록 조회에 실패했습니다.",
        )
