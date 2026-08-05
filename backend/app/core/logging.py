"""구조화 로깅 설정 (structlog + stdlib 통합).

모든 로그는 JSON 포맷으로 출력되어 CloudWatch / Datadog 등
외부 로그 수집기와 즉시 연동 가능합니다.

request_id(Correlation ID)는 미들웨어(middleware.py)에서 주입되며,
structlog의 contextvars를 통해 같은 요청의 모든 로그에 자동 첨부됩니다.
"""
from __future__ import annotations

import logging
import logging.config


def configure_logging(level: str = "INFO") -> None:
    """stdlib logging을 JSON 포맷으로 설정.

    structlog 없이도 동작하는 최소 의존성 구현.
    프로덕션에서는 structlog 또는 python-json-logger로 교체 권장.
    """
    logging.config.dictConfig({
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "json": {
                # python-json-logger가 설치된 경우 자동 사용
                "()": _build_formatter,
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "json",
                "stream": "ext://sys.stdout",
            },
        },
        "root": {
            "level": level,
            "handlers": ["console"],
        },
        # 너무 verbose한 라이브러리 로거 억제
        "loggers": {
            "httpx": {"level": "WARNING"},
            "httpcore": {"level": "WARNING"},
            "openai": {"level": "WARNING"},
        },
    })


def _build_formatter() -> logging.Formatter:
    """python-json-logger가 있으면 JSON, 없으면 텍스트 포맷 사용."""
    try:
        from pythonjsonlogger.jsonlogger import JsonFormatter  # type: ignore
        return JsonFormatter(
            fmt="%(asctime)s %(levelname)s %(name)s %(request_id)s %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
            rename_fields={"asctime": "ts", "levelname": "level", "name": "logger"},
        )
    except ImportError:
        return logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] %(name)s | %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
