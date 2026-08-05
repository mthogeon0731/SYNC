"""독립 스케줄러 워커 — API 서버와 완전히 분리된 단독 프로세스.

실행 (backend/ 디렉터리 기준, venv 활성화 후):
    python scheduler_worker.py

종료: Ctrl+C 또는 SIGTERM 수신 시 Graceful Shutdown.

설계 원칙:
- API 워커를 N개로 늘려도 이 프로세스는 1개만 실행 → 스케줄러 중복 없음
- API 서버 재시작과 무관하게 스케줄러 계속 동작
- 클라이언트(Supabase, OpenAI, httpx)를 독자적으로 초기화
"""
from __future__ import annotations

import asyncio
import logging

from dotenv import load_dotenv

load_dotenv()  # .env 로드 — 모든 app.* import 전에 실행

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402

configure_logging()

import httpx  # noqa: E402
from openai import AsyncOpenAI  # noqa: E402
from supabase import AsyncClient, acreate_client  # noqa: E402

logger = logging.getLogger(__name__)


async def main() -> None:
    try:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        from apscheduler.triggers.cron import CronTrigger
        from apscheduler.triggers.interval import IntervalTrigger
    except ImportError as exc:
        raise ImportError(
            "APScheduler가 설치되지 않았습니다. pip install 'apscheduler>=3.10.0'"
        ) from exc

    from app.core.scheduler import run_daily_job_all_users, run_nudge_check_job

    cfg = get_settings()

    # ── 클라이언트 초기화 ─────────────────────────────────────────
    supabase: AsyncClient = await acreate_client(cfg.supabase_url, cfg.supabase_key)
    openai_client = AsyncOpenAI(api_key=cfg.openai_api_key)
    http = httpx.AsyncClient(timeout=cfg.serper_timeout)

    # ── 스케줄러 구성 ─────────────────────────────────────────────
    scheduler = AsyncIOScheduler()

    scheduler.add_job(
        run_daily_job_all_users,
        CronTrigger(hour=0, minute=0),
        kwargs={"supabase": supabase},
        id="daily_happiness_compression",
        replace_existing=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        run_nudge_check_job,
        IntervalTrigger(minutes=5),
        kwargs={"supabase": supabase, "openai": openai_client, "http": http},
        id="nudge_check",
        replace_existing=True,
        misfire_grace_time=30,
    )

    scheduler.start()
    logger.info("✅ 스케줄러 워커 기동 완료 — 자정 배치 + 5분 넛지 가동")

    # ── Ctrl+C / SIGTERM 수신까지 대기 ───────────────────────────
    try:
        await asyncio.sleep(float("inf"))
    finally:
        scheduler.shutdown(wait=False)
        await http.aclose()
        logger.info("🛑 스케줄러 워커 종료 완료")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
