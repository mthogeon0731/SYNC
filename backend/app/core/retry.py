"""외부 API 재시도 데코레이터 (Exponential Backoff).

tenacity 라이브러리 기반. 일시적인 네트워크 오류 시
자동으로 최대 3회 재시도하고, 재시도 간격은 지수적으로 증가합니다.

적용 대상:
- OpenAI API (429 Too Many Requests, 5xx, 연결·타임아웃 오류 — 400/401/404 등 영구 오류는 즉시 실패)
- Serper API (네트워크 오류)

사용법:
    @with_openai_retry
    async def call_openai(): ...

    @with_http_retry
    async def call_serper(): ...
"""
from __future__ import annotations

import logging
from functools import wraps
from typing import Any, Callable, TypeVar

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])


def _make_retry(
    *,
    max_attempts: int,
    wait_min: float,
    wait_max: float,
    retry_exceptions: tuple[type[Exception], ...],
    label: str,
) -> Callable[[F], F]:
    """재시도 데코레이터 팩토리.

    tenacity가 설치된 경우: tenacity 사용 (권장)
    미설치 시: 간이 구현 폴백 (기능 동일, 단순화)
    """
    try:
        from tenacity import (  # type: ignore
            retry,
            retry_if_exception_type,
            stop_after_attempt,
            wait_exponential,
            before_sleep_log,
            RetryError,
        )

        def decorator(fn: F) -> F:
            return retry(
                reraise=True,
                stop=stop_after_attempt(max_attempts),
                wait=wait_exponential(multiplier=1, min=wait_min, max=wait_max),
                retry=retry_if_exception_type(retry_exceptions),
                before_sleep=before_sleep_log(logger, logging.WARNING),
            )(fn)  # type: ignore

        return decorator  # type: ignore

    except ImportError:
        logger.warning("tenacity 미설치 — 간이 재시도 폴백 사용 (pip install tenacity 권장)")

        def decorator(fn: F) -> F:  # type: ignore
            import asyncio as _asyncio

            @wraps(fn)
            async def wrapper(*args: Any, **kwargs: Any) -> Any:
                delay = wait_min
                for attempt in range(1, max_attempts + 1):
                    try:
                        return await fn(*args, **kwargs)
                    except retry_exceptions as exc:
                        if attempt == max_attempts:
                            raise
                        logger.warning(
                            "%s 재시도 %d/%d (%.1fs 후): %s",
                            label, attempt, max_attempts, delay, exc,
                        )
                        await _asyncio.sleep(delay)
                        delay = min(delay * 2, wait_max)

            return wrapper  # type: ignore

        return decorator  # type: ignore


# ── 공개 데코레이터 ────────────────────────────────────────────────
def _openai_retryable_exceptions() -> tuple[type[Exception], ...]:
    """재시도 대상 OpenAI 예외 목록.

    APIStatusError(모든 HTTP 오류의 기반)를 넣으면 4xx까지 3회 호출 후 늦게 실패하므로
    일시 오류(연결·타임아웃, 429, 5xx)만 지정한다.
    """
    try:
        from openai import APIConnectionError, InternalServerError, RateLimitError  # type: ignore
        return (APIConnectionError, RateLimitError, InternalServerError)
    except ImportError:
        return (Exception,)


def _http_retryable_exceptions() -> tuple[type[Exception], ...]:
    try:
        import httpx
        return (httpx.TransportError, httpx.TimeoutException)
    except ImportError:
        return (Exception,)


with_openai_retry: Callable[[F], F] = _make_retry(
    max_attempts=3,
    wait_min=1.0,
    wait_max=8.0,
    retry_exceptions=_openai_retryable_exceptions(),
    label="OpenAI",
)

with_http_retry: Callable[[F], F] = _make_retry(
    max_attempts=3,
    wait_min=0.5,
    wait_max=4.0,
    retry_exceptions=_http_retryable_exceptions(),
    label="HTTP",
)
