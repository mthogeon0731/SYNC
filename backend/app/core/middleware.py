"""요청 수명 주기 미들웨어 — 모두 순수 ASGI.

(BaseHTTPMiddleware는 한 겹마다 태스크·스트림을 새로 만들어 요청당 CPU의 약 1/4을 썼다 — 2026-11 실측)

바깥 → 안쪽 순서 (등록은 app/__init__.py)
1. RequestIDMiddleware       — Correlation ID (contextvars 기반, 비동기 안전) + 보안 응답 헤더
2. RequestDurationMiddleware — 처리 시간 계측 + 스마트 로그 레벨 분기
   - LOG_ALL_REQUESTS=false 시 4xx/5xx + slow 요청만 기록 (로그 비용 절감)
   - LOG_ALL_REQUESTS=true  시 모든 요청 INFO 로그 (dev 기본)
3. RateLimitMiddleware       — IP 기반 슬라이딩 윈도우 (Settings 연동, 버킷 키는 라우트 템플릿)
   - asyncio.Lock + 백그라운드 cleanup (메모리 누수 방지)
   - CancelledError 처리로 우아한 종료 보장 (Graceful Shutdown)
   - 다중 워커 환경 감지 경고
4. BodySizeLimitMiddleware   — 요청 본문 상한(크기·수신 시간). 본문을 여기서 다 받은 뒤 안쪽으로 넘긴다
5. InFlightLimitMiddleware   — 처리 중인 요청 수 상한. 넘으면 줄 세우지 않고 바로 503 (과부하 차단)
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
import uuid
from collections import deque
from contextvars import ContextVar
from urllib.parse import urlsplit

from fastapi import Response
from starlette.datastructures import Headers, MutableHeaders
from starlette.routing import Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_logger = logging.getLogger(__name__)

# ── Correlation ID ContextVar (비동기 태스크별 독립) ──────────────
_request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")


def get_request_id() -> str:
    return _request_id_ctx.get()


class _RequestIDFilter(logging.Filter):
    """루트 핸들러에 부착 — 모든 로그 레코드에 request_id 자동 주입."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = _request_id_ctx.get()  # type: ignore[attr-defined]
        return True


def install_request_id_filter() -> None:
    # 로거 필터는 자식 로거(app.*)에서 전파된 레코드에 적용되지 않으므로 루트 핸들러에 부착
    # (configure_logging()이 먼저 핸들러를 만들어 둬야 함 — main.py에서 import 전에 호출)
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, _RequestIDFilter) for f in handler.filters):
            handler.addFilter(_RequestIDFilter())


# ── 1. Correlation ID 미들웨어 ────────────────────────────────────
# 클라이언트가 보낸 ID는 이 형식일 때만 받는다 — 그대로 로그·응답 헤더에 실리므로 긴 문자열·임의 문자를 막는다
_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")

# 모든 API 응답에 붙이는 보안 헤더. 응답은 개인 데이터가 든 JSON이라 브라우저·중간 캐시에 남기지 않는다
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Strict-Transport-Security": "max-age=31536000",
}


class RequestIDMiddleware:
    """모든 요청에 request_id를 발급하고 contextvars로 전파. 응답에는 보안 헤더를 붙인다."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        supplied = Headers(scope=scope).get("x-request-id", "")
        request_id = supplied if _REQUEST_ID_RE.fullmatch(supplied) else str(uuid.uuid4())
        scope.setdefault("state", {})["request_id"] = request_id  # request.state.request_id

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                message.setdefault("headers", [])
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                for name, value in _SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        token = _request_id_ctx.set(request_id)
        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            _request_id_ctx.reset(token)


# ── 2. 요청 처리 시간 계측 미들웨어 ──────────────────────────────
_SHED_KEY = "sync.shed"  # InFlightLimitMiddleware가 과부하로 돌려보낸 요청의 scope에 남기는 표시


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


class RequestDurationMiddleware:
    """요청 처리 시간 계측 + 스마트 로그 레벨 분기.

    prod 환경에서 LOG_ALL_REQUESTS=false 설정 시
    정상(200 OK) 요청은 로그를 생략하여 로그 스토리지 비용을 절감합니다.
    X-Response-Time 헤더로 클라이언트에도 처리 시간 노출 (응답 헤더가 나가는 시점까지의 시간).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        from app.core.config import get_settings
        cfg = get_settings()
        self._log_all = cfg.log_all_requests
        self._threshold = cfg.slow_request_threshold_ms

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()

        async def timed_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                duration_ms = (time.perf_counter() - start) * 1000
                status_code = message["status"]
                message.setdefault("headers", [])
                MutableHeaders(scope=message)["X-Response-Time"] = f"{duration_ms:.1f}ms"
                # 과부하로 돌려보낸 요청은 InFlightLimitMiddleware가 묶어서 남긴다 — 거절마다 한 줄이면 로그가 부하를 더한다
                if not scope.get(_SHED_KEY) and _should_log(status_code, duration_ms, self._log_all, self._threshold):
                    _logger.log(
                        _log_level_for(status_code, duration_ms, self._threshold),
                        "REQUEST | method=%s path=%s status=%d duration=%.1fms request_id=%s",
                        scope["method"],
                        scope["path"],
                        status_code,
                        duration_ms,
                        get_request_id(),
                    )
            await send(message)

        await self.app(scope, receive, timed_send)


# ── 3. 슬라이딩 윈도우 Rate Limiter ──────────────────────────────
_CLEANUP_INTERVAL_SEC = 300
# Redis가 응답하지 않을 때 한도 확인 한 번이 요청을 붙잡는 최대 시간, 그리고 실패 뒤 Redis를 건너뛰는 시간.
# 타임아웃이 없으면 Redis 장애가 곧 전체 장애가 되고, 차단기가 없으면 장애 동안 모든 요청이 타임아웃만큼씩 느려진다
_REDIS_TIMEOUT_SEC = 1.0
_REDIS_RETRY_AFTER_SEC = 30.0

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
        self._redis_down_until = 0.0  # 이 시각(monotonic)까지는 Redis를 부르지 않고 인메모리로 센다
        self._windows: dict[tuple[str, str, int], deque[float]] = {}  # (주체, 버킷, window_sec)
        self._lock = asyncio.Lock()
        self._cleanup_task: asyncio.Task | None = None

    async def startup(self, redis_url: str) -> None:
        """lifespan 기동 시 호출. Redis URL이 있으면 Redis 모드로 전환."""
        if redis_url:
            try:
                from redis.asyncio import Redis  # type: ignore[import]
                self._redis = Redis.from_url(
                    redis_url,
                    decode_responses=True,
                    socket_connect_timeout=_REDIS_TIMEOUT_SEC,
                    socket_timeout=_REDIS_TIMEOUT_SEC,
                )
                self._script = self._redis.register_script(_LUA_SLIDING_WINDOW)
            except Exception as exc:
                # 클라이언트를 만들지 못함(주소 형식 오류·패키지 없음) — 아래 인메모리 모드로 간다
                _logger.warning("Redis 설정 실패 — 인메모리 모드로 폴백 | error=%s", type(exc).__name__)
                self._redis = None
            else:
                self._start_memory_cleanup()  # Redis 장애 때 인메모리로 센 키도 정리되게
                # URL에 비밀번호·토큰이 들어 있을 수 있어 호스트명만 기록
                host = urlsplit(redis_url).hostname
                try:
                    await self._redis.ping()
                    _logger.info("Rate Limiter: Redis 모드 (%s)", host)
                except Exception as exc:
                    # 기동 순간에만 못 붙은 것일 수 있다 — 클라이언트를 버리지 않고, 붙을 때까지 인메모리로 센다
                    # (버리면 이 프로세스만 끝까지 따로 세어, 복제본을 늘렸을 때 한도가 조용히 느슨해진다)
                    self._redis_down_until = time.monotonic() + _REDIS_RETRY_AFTER_SEC
                    _logger.warning(
                        "Redis 연결 실패 — 연결될 때까지 인메모리로 셈 (%s) | error=%s", host, type(exc).__name__,
                    )
                return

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
        # 키마다 자기 window(키의 마지막 원소)로 정리한다 — 분당 버킷과 일일 버킷이 섞여 있어
        # 한 값으로 정리하면 일일 버킷이 60초 만에 지워져 일일 상한이 무력해진다
        now = time.monotonic()
        async with self._lock:
            stale = [
                key for key, dq in self._windows.items()
                if not dq or dq[-1] < now - key[2]
            ]
            for key in stale:
                del self._windows[key]
        if stale:
            _logger.debug("Rate limiter: %d개 만료 키 정리", len(stale))

    async def is_allowed(
        self, subject: str, bucket: str, limit: int, window_sec: int
    ) -> bool:
        """subject(IP 또는 "user:<id>")가 bucket에서 window_sec 동안 limit회 안이면 True — 호출할 때마다 한 번 센다."""
        now = time.monotonic()
        if self._redis is not None and now >= self._redis_down_until:
            retrying = self._redis_down_until > 0
            if retrying:
                # 장애 뒤 다시 시도 — 이번 한 건만 Redis를 시험한다. 그동안 들어오는 요청은 타임아웃을 기다리지 않고 인메모리로 센다
                self._redis_down_until = now + _REDIS_RETRY_AFTER_SEC
            try:
                allowed = bool(await self._script(
                    keys=[f"rl:{subject}:{bucket}"],
                    args=[time.time(), window_sec, limit, str(uuid.uuid4())],
                ))
            except Exception as exc:
                # Redis 장애 동안 한도를 통째로 여는 대신 이 프로세스의 메모리로 센다 — 서비스는 계속 받되
                # 사용자별 OpenAI·Tmap 한도(app.core.limits)가 그 구간에 무제한이 되지 않게.
                # 잠시 Redis를 건너뛴다 — 장애 동안 요청마다 타임아웃을 기다리지 않게 (지나면 다시 시도해 스스로 복귀)
                already_down = not retrying and time.monotonic() < self._redis_down_until  # 같은 순간의 다른 요청이 이미 기록했다
                self._redis_down_until = time.monotonic() + _REDIS_RETRY_AFTER_SEC
                if not already_down:
                    _logger.warning(
                        "Redis Rate Limiter 오류 — %d초 동안 인메모리로 셈 | error=%s",
                        _REDIS_RETRY_AFTER_SEC, type(exc).__name__,
                    )
            else:
                if retrying:
                    self._redis_down_until = 0.0  # 복귀
                return allowed
        return await self._memory_is_allowed((subject, bucket, window_sec), limit, window_sec)

    async def _memory_is_allowed(
        self, key: tuple[str, str, int], limit: int, window_sec: int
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

_UNMATCHED_ROUTE = "(unmatched)"
HEALTH_PATH = "/healthz"  # 배포 헬스체크 경로 — IP 한도와 처리 중 요청 수 상한에서 뺀다 (라우트는 app/__init__.py)


def _route_template(scope: Scope) -> str:
    """요청이 닿을 라우트의 템플릿 경로(예: /api/schedules/{schedule_id}). 없는 경로·메서드는 한 버킷으로 묶는다.

    원시 경로를 버킷 키로 쓰면 경로 파라미터 값마다(그리고 존재하지 않는 경로마다) 새 버킷이 생겨
    한도가 무력해지고 키가 끝없이 늘어난다. 매칭은 scope["path"] 기준이라 Host 헤더로 바꿀 수 없다.
    """
    for route in scope["app"].router.routes:
        match, _ = route.matches(scope)
        if match is Match.FULL:
            return getattr(route, "path", _UNMATCHED_ROUTE)
    return _UNMATCHED_ROUTE


class RateLimitMiddleware:
    """IP 기반 슬라이딩 윈도우 Rate Limiter. Settings에서 값 읽음.

    비용이 드는 동작(OpenAI·Tmap)의 사용자별 한도는 인증 뒤에 app.core.limits가 따로 건다.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        from app.core.config import get_settings
        cfg = get_settings()
        # 키는 "메서드 경로" — 같은 경로라도 AI를 호출하는 POST만 제한 (GET 리포트 조회는 기본 정책)
        self._policies: dict[str, tuple[int, int]] = {
            "POST /api/insight": (cfg.rate_limit_insight, cfg.rate_limit_window_sec),
            "POST /api/reports/happiness": (cfg.rate_limit_report, cfg.rate_limit_window_sec),
        }
        self._default: tuple[int, int] = (
            cfg.rate_limit_default, cfg.rate_limit_window_sec
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] == HEALTH_PATH:
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        ip = client[0] if client else "unknown"
        path = _route_template(scope)
        # 정책 대상은 메서드별 버킷, 그 외는 라우트 템플릿 단위 기본 버킷
        route_key = f"{scope['method']} {path}"
        if route_key not in self._policies:
            route_key = path
        limit, window = self._policies.get(route_key, self._default)

        if not await limiter.is_allowed(ip, route_key, limit, window):
            _logger.warning(
                "Rate limit 초과 | ip=%s path=%s limit=%d/%ds request_id=%s",
                ip, route_key, limit, window, get_request_id(),
            )
            await Response(
                content='{"detail":"요청이 너무 많습니다. 잠시 후 다시 시도해주세요."}',
                status_code=429,
                media_type="application/json",
                headers={"Retry-After": str(window)},
            )(scope, receive, send)
            return

        await self.app(scope, receive, send)


# ── 4. 요청 본문 상한 — 크기와 수신 시간 ──────────────────────────
MAX_BODY_BYTES = 256 * 1024  # 정상 요청은 수 KB — FastAPI는 인증보다 먼저 본문을 읽고 파싱하므로 여기서 막는다
BODY_RECEIVE_TIMEOUT_SEC = 10.0  # 본문을 다 받을 때까지 기다리는 시간 — 정상 요청의 본문은 헤더와 함께 한 번에 온다


def _refuse_body(status_code: int, detail_json: str) -> Response:
    """본문을 다 읽지 않고 끝내는 응답. 읽다 만 연결은 다시 쓸 수 없으므로 닫게 한다."""
    return Response(
        content=detail_json, status_code=status_code, media_type="application/json", headers={"Connection": "close"},
    )


class BodySizeLimitMiddleware:
    """요청 본문 상한 (순수 ASGI) — 본문을 여기서 끝까지 받은 뒤에 안쪽으로 넘긴다.

    Content-Length가 상한을 넘으면 본문을 읽지 않고 413. 길이를 밝히지 않은(chunked) 본문은 받으면서 세고 넘으면 413.
    본문이 기한 안에 다 오지 않으면 408 — 본문을 보내지 않고 연결만 붙잡는 요청이 안쪽의 처리 중 요청 수 상한
    (InFlightLimitMiddleware)을 채우지 못한다. 실측: 본문 없는 POST 200개로 모든 정상 요청이 503이 됐다.
    """

    def __init__(
        self, app: ASGIApp, max_bytes: int = MAX_BODY_BYTES, receive_timeout: float = BODY_RECEIVE_TIMEOUT_SEC,
    ) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.receive_timeout = receive_timeout

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope["headers"])
        declared = headers.get(b"content-length", b"")
        if declared in (b"", b"0") and b"transfer-encoding" not in headers:
            await self.app(scope, receive, send)  # 본문 없는 요청(조회 대부분) — 받을 것이 없으니 그대로 넘긴다
            return

        too_large = _refuse_body(413, '{"detail":"요청 본문이 너무 큽니다."}')
        if declared.isdigit() and int(declared) > self.max_bytes:
            await too_large(scope, receive, send)
            return

        chunks: list[bytes] = []
        received = 0
        try:
            async with asyncio.timeout(self.receive_timeout):
                while True:
                    message = await receive()
                    if message["type"] != "http.request":
                        return  # 본문을 보내다 연결이 끊겼다 — 응답할 곳이 없다
                    chunk = message.get("body", b"")
                    received += len(chunk)
                    if received > self.max_bytes:
                        break
                    chunks.append(chunk)
                    if not message.get("more_body", False):
                        break
        except TimeoutError:
            await _refuse_body(408, '{"detail":"요청 본문을 제때 받지 못했습니다."}')(scope, receive, send)
            return
        if received > self.max_bytes:
            await too_large(scope, receive, send)
            return

        body = b"".join(chunks)
        delivered = False

        async def replay() -> Message:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()  # 본문 뒤의 receive는 연결 끊김을 알리는 용도다

        await self.app(scope, replay, send)


# ── 5. 처리 중인 요청 수 상한 (과부하 차단) ─────────────────────────
_SHED_LOG_INTERVAL_SEC = 5.0  # 과부하 동안 거절 로그는 이 간격으로 한 줄만 (거절마다 남기면 로그가 부하를 더한다)


class InFlightLimitMiddleware:
    """처리 중인 요청 수 상한 — 넘으면 새 요청을 줄 세우지 않고 바로 503 + Retry-After.

    과부하 때 전부 받아 줄을 세우면 지연과 메모리가 함께 늘다가 전체가 멈춘다(실측: 가상 사용자 1,000명에서 p95 12초).
    넘친 만큼만 빨리 돌려보내면 받은 요청은 평소 속도로 끝난다.
    가장 안쪽에 둔다 — 본문까지 다 받은 요청만 센다(BodySizeLimitMiddleware 참고).
    응답 본문을 다 보낸 시점에 자리를 돌려준다 — 응답 뒤에 도는 BackgroundTasks(증류)는 세지 않는다.
    """

    def __init__(self, app: ASGIApp, limit: int | None = None) -> None:
        self.app = app
        if limit is None:
            from app.core.config import get_settings
            limit = get_settings().max_in_flight
        self.limit = limit
        self.in_flight = 0
        self._shed = 0
        self._last_shed_log = 0.0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] == HEALTH_PATH:
            await self.app(scope, receive, send)
            return

        if self.in_flight >= self.limit:
            self._shed += 1
            now = time.monotonic()
            if now - self._last_shed_log >= _SHED_LOG_INTERVAL_SEC:
                _logger.warning("과부하 — 요청 %d건을 503으로 돌려보냄 | in_flight=%d", self._shed, self.in_flight)
                self._shed, self._last_shed_log = 0, now
            scope[_SHED_KEY] = True
            await Response(
                content='{"detail":"지금 요청이 몰려 있습니다. 잠시 후 다시 시도해주세요."}',
                status_code=503,
                media_type="application/json",
                headers={"Retry-After": "1"},
            )(scope, receive, send)
            return

        self.in_flight += 1
        released = False

        def release() -> None:
            nonlocal released
            if not released:
                released = True
                self.in_flight -= 1

        async def counting_send(message: Message) -> None:
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                release()

        try:
            await self.app(scope, receive, counting_send)
        finally:
            release()  # 응답을 다 보내기 전에 끝난 경우(예외·연결 끊김)
