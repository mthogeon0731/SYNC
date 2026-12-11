"""SYNC 스케줄러 워커 — FastAPI 앱과 별도 프로세스로 실행.

실행 (backend/ 디렉터리, venv 활성화 후):
    python scheduler_worker.py

종료: Ctrl+C 또는 SIGTERM(재배포) — 보낼 시각을 기다리던 푸시를 바로 보낸 뒤 끝낸다

잡 스케줄 (KST 기준):
  [nudge_check]  5분 간격       → 미팅 15분 전 AI 준비 넛지 발송
  [recovery_check] 5분 간격     → 연속 일정 3건 이상이 끝나면 15분 휴식 블록 + Push (회복 넛지)
  [daily_batch]  매일 00:00     → 일일 행복도 로그 압축 (happiness_reports)
  [ltm_distill]  매일 02:00     → 전날 데이터 LTM/Glossary 야간 증류

설계 원칙:
  - API 워커 N개와 무관하게 이 프로세스는 반드시 1개만 실행
  - max_instances=1: 이전 실행이 끝나지 않으면 다음 실행 스킵
  - coalesce=True: 워커 다운 후 재기동 시 밀린 실행을 1회만 처리
"""
from __future__ import annotations

import asyncio
import logging
import signal
import sys
from zoneinfo import ZoneInfo

import httpx
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from dotenv import load_dotenv
from openai import AsyncOpenAI
from supabase import AsyncClient

load_dotenv()  # .env 로드 — 모든 app.* import 전에 실행

from app.core.config import get_settings          # noqa: E402
from app.core.logging import configure_logging    # noqa: E402
from app.core.state import create_supabase        # noqa: E402
from app.core.scheduler import (                  # noqa: E402
    flush_pending_pushes,
    run_daily_job_all_users,
    run_nightly_distill,
    run_nudge_check_job,
    run_recovery_check_job,
)
from app.db.repository import ScheduleRepository  # noqa: E402
from app.services.ai import configure_openai_sem  # noqa: E402

configure_logging()
logger = logging.getLogger(__name__)

_KST = ZoneInfo("Asia/Seoul")


# ── 야간 LTM 증류 잡 ───────────────────────────────────────────────────
async def _ltm_distill_job(supabase: AsyncClient, openai: AsyncOpenAI) -> None:
    """전날 활성 유저 전체의 LTM/Glossary를 야간 증류.

    cron.py의 /api/cron/distill-ltm과 같은 함수(run_nightly_distill)를 쓴다.
    처리한 날짜를 기록하지 않으므로 cron 엔드포인트와 함께 운용하면 같은 날짜가 이중 증류된다(하나만 운용).
    HTTP 자기 호출 없이 직접 실행 — CRON_SECRET 불필요.
    """
    try:
        await run_nightly_distill(ScheduleRepository(supabase), openai)
    except Exception:
        logger.exception("야간 LTM 증류 — 유저 조회 실패")


# ── APScheduler 이벤트 리스너 ──────────────────────────────────────────
def _on_job_executed(event) -> None:
    logger.info("✅ 잡 완료 | id=%s", event.job_id)


def _on_job_error(event) -> None:
    logger.error("❌ 잡 에러 | id=%s error=%s", event.job_id, event.exception)


# ── 메인 ──────────────────────────────────────────────────────────────
async def main() -> None:
    cfg = get_settings()

    # 외부 클라이언트 초기화
    supabase: AsyncClient = await create_supabase(cfg.supabase_url, cfg.supabase_key)
    # SDK 기본 타임아웃(600초)이면 응답 없는 호출이 max_instances=1 잡을 10분간 붙잡음 → 60초 (추론 모델 지연 측정 후 조정)
    # 재시도는 with_openai_retry 한 겹만(SDK 재시도와 곱해지지 않도록 max_retries=0)
    openai   = AsyncOpenAI(api_key=cfg.openai_api_key, timeout=60.0, max_retries=0)
    http     = httpx.AsyncClient(timeout=cfg.serper_timeout)

    configure_openai_sem(cfg.openai_max_concurrent)

    # 스케줄러 초기화
    scheduler = AsyncIOScheduler(timezone=_KST)
    scheduler.add_listener(_on_job_executed, EVENT_JOB_EXECUTED)
    scheduler.add_listener(_on_job_error,    EVENT_JOB_ERROR)

    # ── Job 1: 5분 간격 — 미팅 준비 넛지 ─────────────────────────────
    scheduler.add_job(
        run_nudge_check_job,
        trigger=IntervalTrigger(minutes=5, timezone=_KST),
        args=[supabase, openai, http],
        id="nudge_check",
        name="미팅 준비 넛지 체크",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=60,
        replace_existing=True,
    )

    # ── Job 2: 매일 00:00 KST — 일일 배치 ───────────────────────────
    scheduler.add_job(
        run_daily_job_all_users,
        trigger=CronTrigger(hour=0, minute=0, timezone=_KST),
        args=[supabase],
        id="daily_batch",
        name="일일 배치 (happiness raw_data_log 압축)",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
        replace_existing=True,
    )

    # ── Job 3: 매일 02:00 KST — 야간 LTM 증류 ──────────────────────
    # 시각을 바꾸면 resequence.py의 _NIGHTLY_DISTILL_LAG(지난 날짜 즉시 증류 기준)도 함께 조정
    scheduler.add_job(
        _ltm_distill_job,
        trigger=CronTrigger(hour=2, minute=0, timezone=_KST),
        args=[supabase, openai],
        id="ltm_distill",
        name="야간 LTM/Glossary 증류",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
        replace_existing=True,
    )

    # ── Job 4: 5분 간격 — 회복 넛지 (연속 일정 뒤 15분 휴식 블록) ──────
    scheduler.add_job(
        run_recovery_check_job,
        trigger=IntervalTrigger(minutes=5, timezone=_KST),
        args=[supabase],
        id="recovery_check",
        name="회복 넛지 체크",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=60,
        replace_existing=True,
    )

    scheduler.start()

    logger.info("✅ SYNC 스케줄러 워커 기동 | jobs=%d", len(scheduler.get_jobs()))
    for job in scheduler.get_jobs():
        logger.info(
            "  ├─ [%-12s] %-34s | 다음 실행: %s",
            job.id, job.name, job.next_run_time,
        )

    # 종료 신호까지 대기 — 재배포는 SIGTERM으로 온다. 처리기가 없으면 정리 없이 바로 끝나, 대기 중이던 푸시가 사라진다
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass  # Windows(로컬 개발)는 지원하지 않는다 — Ctrl+C는 아래 KeyboardInterrupt·CancelledError로 받는다
    try:
        await stop.wait()
        logger.info("🛑 종료 신호 수신 — graceful shutdown")
    except (KeyboardInterrupt, asyncio.CancelledError):
        logger.info("🛑 종료 신호 수신 — graceful shutdown")
    finally:
        scheduler.shutdown(wait=False)  # 새 틱을 막는다 (돌고 있던 잡은 취소된다 — 야간 증류 도중이면 남은 사용자는 다음 실행 없음)
        await flush_pending_pushes()
        await http.aclose()
        logger.info("🛑 스케줄러 워커 종료 완료")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
