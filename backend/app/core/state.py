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
from supabase import AsyncClient, AsyncClientOptions, acreate_client

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Supabase(PostgREST) 호출 한 번의 상한. 라이브러리 기본값(120초)이면 DB가 느려질 때 모든 요청이 2분씩 매달려 쌓인다.
# DB의 statement_timeout(8초)보다 조금 길게 — 평소에는 DB가 먼저 끊고, 응답이 아예 오지 않을 때만 이 값이 끊는다
SUPABASE_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


async def create_supabase(url: str, key: str) -> AsyncClient:
    """API 서버와 scheduler_worker가 함께 쓰는 Supabase 클라이언트 생성 — 호출 타임아웃을 건 채로 만든다."""
    return await acreate_client(url, key, options=AsyncClientOptions(postgrest_client_timeout=SUPABASE_TIMEOUT))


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
    # SDK 기본 timeout(600초)이면 응답 지연 시 요청이 오래 매달리므로 상한 지정.
    # 재시도는 app.core.retry.with_openai_retry 한 겹만 — SDK 재시도(기본 2회)와 곱해지면 최대 9회·약 9분이 됨
    _state.openai   = AsyncOpenAI(api_key=cfg.openai_api_key, timeout=60.0, max_retries=0)
    _state.supabase = await create_supabase(cfg.supabase_url, cfg.supabase_key)
    _state.http     = httpx.AsyncClient(timeout=cfg.serper_timeout)

    # ── OpenAI 동시 호출 상한 설정 ────────────────────────────────
    # 요청 경로는 자리를 오래 기다리지 않는다 — 대기 상한을 넘으면 503으로 돌려준다 (워커는 상한 없이 기다린다)
    configure_openai_sem(cfg.openai_max_concurrent, queue_wait=cfg.openai_queue_wait_sec)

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