"""SYNC 앱 패키지 — FastAPI 인스턴스 생성 및 미들웨어/라우터 조립."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.middleware import (
    RateLimitMiddleware,
    RequestDurationMiddleware,
    RequestIDMiddleware,
)
from app.core.state import lifespan
from app.routers import (
    cron_router,
    navigation_router,
    nudges_router,
    push_router,
    resequence_router,
    reports_router,
    schedules_router,
    users_router,
)

cfg = get_settings()

app = FastAPI(
    title="SYNC API",
    description="AI Life OS – 초개인화 장기 기억 및 넛지 엔진",
    version="2.3.0",
    lifespan=lifespan,
    # prod에서는 /docs, /redoc 비활성화
    docs_url="/docs" if not cfg.is_prod else None,
    redoc_url="/redoc" if not cfg.is_prod else None,
)

# ── 미들웨어 (등록 역순 실행: 아래 → 위) ─────────────────────────
# 4. CORS (가장 바깥)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cfg.allowed_origins,
    allow_methods=["*"],
    allow_headers=["*", "X-Request-ID"],
    expose_headers=["X-Request-ID", "X-Response-Time"],
)
# 3. Rate Limit
app.add_middleware(RateLimitMiddleware)
# 2. 요청 처리 시간 계측
app.add_middleware(RequestDurationMiddleware)
# 1. Correlation ID (가장 안쪽 — 먼저 실행)
app.add_middleware(RequestIDMiddleware)

app.include_router(schedules_router)
app.include_router(reports_router)
app.include_router(push_router)
app.include_router(navigation_router)
app.include_router(nudges_router)
app.include_router(resequence_router)
app.include_router(cron_router)
app.include_router(users_router)