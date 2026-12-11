"""SYNC 앱 패키지 — FastAPI 인스턴스 생성 및 미들웨어/라우터 조립."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.middleware import (
    HEALTH_PATH,
    BodySizeLimitMiddleware,
    InFlightLimitMiddleware,
    RateLimitMiddleware,
    RequestDurationMiddleware,
    RequestIDMiddleware,
)
from app.core.state import lifespan
from app.routers import (
    calendar_sync_router,
    cron_router,
    graph_router,
    navigation_router,
    nudges_router,
    push_router,
    resequence_router,
    reports_router,
    schedules_router,
    users_router,
)
from app.services.ai import AIBusyError

cfg = get_settings()

app = FastAPI(
    title="SYNC API",
    description="AI Life OS – 초개인화 장기 기억 및 넛지 엔진",
    version="2.3.0",
    lifespan=lifespan,
    # prod에서는 /docs, /redoc, /openapi.json(스키마) 비활성화
    docs_url="/docs" if not cfg.is_prod else None,
    redoc_url="/redoc" if not cfg.is_prod else None,
    openapi_url="/openapi.json" if not cfg.is_prod else None,
)

# ── 미들웨어 (등록 역순 실행: 아래 → 위, 마지막 등록이 가장 바깥) ──────
# 6. 처리 중 요청 수 상한 (가장 안쪽 — 본문까지 다 받은 요청만 센다. 본문을 보내지 않는 연결이 자리를 채우지 못한다)
app.add_middleware(InFlightLimitMiddleware)
# 5. 본문 상한: 크기 + 수신 시간 (413·408도 Rate Limit·로그·보안 헤더·CORS를 거쳐 나간다)
app.add_middleware(BodySizeLimitMiddleware)
# 4. Rate Limit
app.add_middleware(RateLimitMiddleware)
# 3. 요청 처리 시간 계측
app.add_middleware(RequestDurationMiddleware)
# 2. Correlation ID
app.add_middleware(RequestIDMiddleware)
# 1. CORS (가장 바깥 — 마지막에 등록해야 429·503·preflight 응답에도 CORS 헤더가 붙고 preflight가 rate limit을 소모하지 않음)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cfg.allowed_origins,
    allow_methods=["*"],
    allow_headers=["*", "X-Request-ID"],
    expose_headers=["X-Request-ID", "X-Response-Time"],
)


@app.exception_handler(AIBusyError)
async def _ai_busy(_request: Request, _exc: AIBusyError) -> JSONResponse:
    """OpenAI 호출 자리가 대기 상한 안에 나지 않음 — 줄을 더 세우지 않고 잠시 뒤 다시 오게 한다."""
    return JSONResponse(
        {"detail": "지금 요청이 몰려 있습니다. 잠시 후 다시 시도해주세요."},
        status_code=503,
        headers={"Retry-After": "5"},
    )


@app.get(HEALTH_PATH, include_in_schema=False)
async def healthz() -> dict:
    """배포 헬스체크용 — 인증·DB 없이 프로세스가 요청을 받는지만 답한다 (DB를 확인하면 Supabase 장애가 재시작 반복이 된다)."""
    return {"status": "ok"}


app.include_router(schedules_router)
app.include_router(calendar_sync_router)
app.include_router(reports_router)
app.include_router(push_router)
app.include_router(navigation_router)
app.include_router(nudges_router)
app.include_router(resequence_router)
app.include_router(cron_router)
app.include_router(users_router)
app.include_router(graph_router)