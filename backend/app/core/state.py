"""애플리케이션 런타임 클라이언트 및 lifespan 관리.

스케줄러(APScheduler)는 이 파일에서 완전히 분리되었습니다.
별도 프로세스로 실행: python scheduler_worker.py

lifespan 책임:
- 외부 클라이언트(OpenAI, Supabase, httpx) 초기화·정리
- OpenAI Semaphore 설정 (동시 호출 상한)
- Rate Limiter 초기화 (Redis 또는 인메모리)
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from openai import AsyncOpenAI
from supabase import AsyncClient, acreate_client

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class AppState:
    openai:   AsyncOpenAI
    supabase: AsyncClient
    http:     httpx.AsyncClient


_state = AppState()


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ARG001
    from app.core.middleware import install_request_id_filter, limiter
    from app.services.ai import configure_openai_sem

    cfg = get_settings()

    # ── 클라이언트 초기화 ─────────────────────────────────────────
    _state.openai   = AsyncOpenAI(api_key=cfg.openai_api_key)
    _state.supabase = await acreate_client(cfg.supabase_url, cfg.supabase_key)
    _state.http     = httpx.AsyncClient(timeout=cfg.serper_timeout)

    # ── OpenAI 동시 호출 상한 설정 ────────────────────────────────
    configure_openai_sem(cfg.openai_max_concurrent)

    # ── 로깅 필터 설치 ────────────────────────────────────────────
    install_request_id_filter()

    # ── Rate Limiter 시작 (Redis URL 있으면 Redis 모드) ───────────
    await limiter.startup(cfg.redis_url)

    logger.info("✅ 앱 기동 완료 (스케줄러는 scheduler_worker.py에서 별도 실행)")

    try:
        yield
    finally:
        await limiter.shutdown()
        await _state.http.aclose()
        logger.info("🛑 앱 종료")


# ── Depends 공급자 ────────────────────────────────────────────────
def get_openai()   -> AsyncOpenAI:       return _state.openai
def get_supabase() -> AsyncClient:       return _state.supabase
def get_http()     -> httpx.AsyncClient: return _state.http