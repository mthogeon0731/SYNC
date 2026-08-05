"""요청 수명 주기 미들웨어.

1. RequestIDMiddleware       — Correlation ID (contextvars 기반, 비동기 안전)
2. RequestDurationMiddleware — 처리 시간 계측 + 스마트 로그 레벨 분기
   - LOG_ALL_REQUESTS=false 시 4xx/5xx + slow 요청만 기록 (로그 비용 절감)
   - LOG_ALL_REQUESTS=true  시 모든 요청 INFO 로그 (dev 기본)
3. RateLimitMiddleware       — IP 기반 슬라이딩 윈도우 (Settings 연동)
   - asyncio.Lock + 백그라운드 cleanup (메모리 누수 방지)
   - CancelledError 처리로 우아한 종료 보장 (Graceful Shutdown)
   - 다중 워커 환경 감지 경고
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from collections import deque
from contextvars import ContextVar
from typing import Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

_logger = logging.getLogger(__name__)

# ── Correlation ID ContextVar (비동기 태스크별 독립) ──────────────
_request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")


def get_request_id() -> str:
    return _request_id_ctx.get()


class _RequestIDFilter(logging.Filter):
    """루트 로거에 부착 — 모든 로그 레코드에 request_id 자동 주입."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = _request_id_ctx.get()  # type: ignore[attr-defined]
        return True


def install_request_id_filter() -> None:
    root = logging.getLogger()
    if not any(isinstance(f, _RequestIDFilter) for f in root.filters):
        root.addFilter(_RequestIDFilter())


# ── 1. Correlation ID 미들웨어 ────────────────────────────────────
class RequestIDMiddleware(BaseHTTPMiddleware):
    """모든 요청에 request_id를 발급하고 contextvars로 전파."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        token = _request_id_ctx.set(request_id)
        request.state.request_id = request_id
        try:
            response = await call_next(request)
        finally:
            _request_id_ctx.reset(token)
        response.headers["X-Request-ID"] = request_id
        return response


# ── 2. 요청 처리 시간 계측 미들웨어 ──────────────────────────────
def _should_log(status_code: int, duration_ms: float, log_all: bool, threshold_ms: float) -> bool:
    """로그 출력 여부 결정.

    log_all=True  → 항상 로그 (dev 기본)
    log_all=False → 에러(4xx/5xx) 또는 slow 요청만 로그 (prod 권장)
    """
    if log_all:
        return True
    return status_code >= 400 or duration_ms > threshold_ms


def _log_level_for(status_code: int, duration_ms: float, threshold_ms: float) -> int:
    """상태 코드 + 응답 시간에 따른 로그 레벨 결정.

    5xx           → ERROR
    4xx           → WARNING
    slow (>threshold) → WARNING
    정상           → INFO
    """
    if status_code >= 500:
        return logging.ERROR
    if status_code >= 400 or duration_ms > threshold_ms:
        return logging.WARNING
    return logging.INFO


class RequestDurationMiddleware(BaseHTTPMiddleware):
    """요청 처리 시간 계측 + 스마트 로그 레벨 분기.

    prod 환경에서 LOG_ALL_REQUESTS=false 설정 시
    정상(200 OK) 요청은 로그를 생략하여 로그 스토리지 비용을 절감합니다.
    X-Response-Time 헤더로 클라이언트에도 처리 시간 노출.
    """

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)
        from app.core.config import get_settings
        cfg = get_settings()
        self._log_all = cfg.log_all_requests
        self._threshold = cfg.slow_request_threshold_ms

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000

        response.headers["X-Response-Time"] = f"{duration_ms:.1f}ms"

        if _should_log(response.status_code, duration_ms, self._log_all, self._threshold):
            level = _log_level_for(response.status_code, duration_ms, self._threshold)
            _logger.log(
                level,
                "REQUEST | method=%s path=%s status=%d duration=%.1fms request_id=%s",
                request.method,
                request.url.path,
                response.status_code,
                duration_ms,
                get_request_id(),
            )

        return response


# ── 3. 슬라이딩 윈도우 Rate Limiter ──────────────────────────────
_CLEANUP_INTERVAL_SEC = 300

# Redis Lua 스크립트 — 원자적 슬라이딩 윈도우 (ZSET 기반)
# KEYS[1]: Redis 키 / ARGV: now(float), window_sec, limit, member(UUID)
_LUA_SLIDING_WINDOW = """
local key   = KEYS[1]
local now    = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit  = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
if count < limit then
    redis.call('ZADD', key, now, member)
    redis.call('EXPIRE', key, math.ceil(window) + 1)
    return 1
end
return 0
"""


class _RateLimiter:
    """IP + 경로별 슬라이딩 윈도우 Rate Limiter.

    Redis 모드 (REDIS_URL 설정 시):
        Lua 스크립트로 원자적 처리 → 멀티 워커 환경에서도 정확한 차단
    인메모리 모드 (기본):
        asyncio.Lock + deque → 단일 워커 전용, 빠른 개발·테스트용
    """

    def __init__(self) -> None:
        self._redis = None
        self._script = None
        self._windows: dict[tuple[str, str], deque[float]] = {}
        self._lock = asyncio.Lock()
        self._cleanup_task: asyncio.Task | None = None

    async def startup(self, redis_url: str) -> None:
        """lifespan 기동 시 호출. Redis URL이 있으면 Redis 모드로 전환."""
        if redis_url:
            try:
                from redis.asyncio import Redis  # type: ignore[import]
                self._redis = Redis.from_url(redis_url, decode_responses=True)
                await self._redis.ping()
                self._script = self._redis.register_script(_LUA_SLIDING_WINDOW)
                _logger.info("Rate Limiter: Redis 모드 (%s)", redis_url)
                return
            except Exception as exc:
                _logger.warning(
                    "Redis 연결 실패 — 인메모리 모드로 폴백 | error=%s", exc
                )
                self._redis = None

        self._warn_if_multiworker()
        self._start_memory_cleanup()
        _logger.info("Rate Limiter: 인메모리 모드")

    async def shutdown(self) -> None:
        """lifespan 종료 시 호출."""
        if self._cleanup_task and not self._cleanup_task.done():
            self._cleanup_task.cancel()
        if self._redis:
            await self._redis.aclose()

    def _start_memory_cleanup(self) -> None:
        if self._cleanup_task is None or self._cleanup_task.done():
            self._cleanup_task = asyncio.create_task(
                self._cleanup_loop(), name="rate_limiter_cleanup"
            )

    @staticmethod
    def _warn_if_multiworker() -> None:
        worker_id = os.environ.get("APP_WORKER_ID") or os.environ.get("WEB_CONCURRENCY")
        if worker_id and str(worker_id) not in ("", "1"):
            _logger.warning(
                "⚠️  다중 워커 환경 감지 (worker=%s). "
                "인메모리 Rate Limiter는 워커 간 상태를 공유하지 않습니다. "
                "REDIS_URL을 설정하여 Redis 모드로 전환을 권장합니다.",
                worker_id,
            )

    async def _cleanup_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(_CLEANUP_INTERVAL_SEC)
                await self._purge_stale_keys()
        except asyncio.CancelledError:
            _logger.debug("Rate limiter cleanup 태스크 종료 (Graceful Shutdown)")
            raise

    async def _purge_stale_keys(self) -> None:
        now = time.monotonic()
        async with self._lock:
            stale = [
                key for key, dq in self._windows.items()
                if not dq or dq[-1] < now - 60
            ]
            for key in stale:
                del self._windows[key]
        if stale:
            _logger.debug("Rate limiter: %d개 만료 키 정리", len(stale))

    async def is_allowed(
        self, ip: str, route_key: str, limit: int, window_sec: int
    ) -> bool:
        if self._redis is not None:
            return await self._redis_is_allowed(f"rl:{ip}:{route_key}", limit, window_sec)
        return await self._memory_is_allowed((ip, route_key), limit, window_sec)

    async def _redis_is_allowed(self, key: str, limit: int, window_sec: int) -> bool:
        try:
            result = await self._script(
                keys=[key],
                args=[time.time(), window_sec, limit, str(uuid.uuid4())],
            )
            return bool(result)
        except Exception as exc:
            _logger.warning("Redis Rate Limiter 오류 — 요청 허용 처리 | error=%s", exc)
            return True  # fail-open: Redis 장애 시 서비스 차단보다 허용 우선

    async def _memory_is_allowed(
        self, key: tuple[str, str], limit: int, window_sec: int
    ) -> bool:
        now = time.monotonic()
        async with self._lock:
            dq = self._windows.setdefault(key, deque())
            while dq and dq[0] < now - window_sec:
                dq.popleft()
            if len(dq) >= limit:
                return False
            dq.append(now)
            return True


limiter = _RateLimiter()


class RateLimitMiddleware(BaseHTTPMiddleware):
    """IP 기반 슬라이딩 윈도우 Rate Limiter. Settings에서 값 읽음."""

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)
        from app.core.config import get_settings
        cfg = get_settings()
        self._policies: dict[str, tuple[int, int]] = {
            "/api/insight": (cfg.rate_limit_insight, cfg.rate_limit_window_sec),
        }
        self._default: tuple[int, int] = (
            cfg.rate_limit_default, cfg.rate_limit_window_sec
        )

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        ip = request.client.host if request.client else "unknown"
        path = request.url.path
        limit, window = self._policies.get(path, self._default)

        if not await limiter.is_allowed(ip, path, limit, window):
            _logger.warning(
                "Rate limit 초과 | ip=%s path=%s limit=%d/%ds request_id=%s",
                ip, path, limit, window, get_request_id(),
            )
            return Response(
                content='{"detail":"요청이 너무 많습니다. 잠시 후 다시 시도해주세요."}',
                status_code=429,
                media_type="application/json",
                headers={"Retry-After": str(window)},
            )

        return await call_next(request)
