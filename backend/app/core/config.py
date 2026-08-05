"""애플리케이션 설정.

pydantic-settings BaseSettings:
- .env 자동 로드, 타입 캐스팅, 누락 키 명확한 ValidationError
- prod 환경 보안 필수 값 기동 시 강제 검증
"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_cfg_logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    # ── 실행 환경 ───────────────────────────────────────────────────
    app_env: Literal["dev", "staging", "prod"] = "dev"

    # ── 필수 외부 서비스 키 ─────────────────────────────────────────
    openai_api_key: str
    supabase_url: str
    supabase_key: str
    supabase_jwt_secret: str = ""   # prod에서는 필수
    serper_api_key: str = ""

    # ── CORS ────────────────────────────────────────────────────────
    allowed_origins: list[str] = ["http://localhost:3000"]

    # ── AI / 검색 튜닝 ──────────────────────────────────────────────
    serper_timeout: float = 5.0
    serper_results: int = 3
    ai_model: str = "gpt-4o-mini"
    schedule_history_limit: int = 8
    openai_max_concurrent: int = 20   # 앱 전역 OpenAI 동시 호출 상한

    # ── Redis (Rate Limiter) ────────────────────────────────────────
    # 미설정 시 인메모리 모드(단일 워커 전용)로 동작
    redis_url: str = ""

    # ── Rate Limit ──────────────────────────────────────────────────
    rate_limit_insight: int = 10
    rate_limit_report: int = 3
    rate_limit_default: int = 60
    rate_limit_window_sec: int = 60

    # ── 쿼리 안전 제한 (Unbounded Query 방어) ───────────────────────
    # 배열 반환 쿼리의 하드 상한 — 클라이언트 버그/봇 공격 방어
    query_max_limit: int = 200

    # ── 로깅 비용 최적화 ────────────────────────────────────────────
    # 이 값(ms) 초과 시 WARNING 레벨로 상세 로그
    slow_request_threshold_ms: float = 500.0
    # True  → 200 OK도 INFO 로그 (dev 기본값)
    # False → 4xx/5xx + slow 요청만 로그 (prod 권장)
    log_all_requests: bool = True

    # ── Web Push (VAPID) ───────────────────────────────────────────
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:contact@example.com"

    # ── Nominatim (OSM 지오코딩 — User-Agent 연락처 요구) ────────────
    nominatim_contact_email: str = "contact@example.com"

    # ── Tmap (SKT) ─────────────────────────────────────────────────
    tmap_api_key: str = ""

    # ── Naver Cloud Platform (지도 시각화 + 지오코딩) ───────────────
    naver_map_client_id: str = ""
    naver_map_client_secret: str = ""

    # ── Kakao (키워드 지오코딩 — 상호명 검색 1순위) ─────────────────
    kakao_rest_api_key: str = ""

    # ── Cron Job 보안 ──────────────────────────────────────────────
    cron_secret: str = ""

    # ── 개발 편의 ───────────────────────────────────────────────────
    dev_mode: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @model_validator(mode="after")
    def _validate_prod_requirements(self) -> "Settings":
        """prod 환경 보안 필수 값 검증."""
        if self.app_env == "prod":
            if not self.supabase_jwt_secret:
                raise ValueError(
                    "prod 환경에서는 SUPABASE_JWT_SECRET이 반드시 설정되어야 합니다."
                )
            if self.dev_mode:
                raise ValueError(
                    "prod 환경에서는 DEV_MODE를 활성화할 수 없습니다. 보안 정책 위반."
                )
            if self.log_all_requests:
                _cfg_logger.warning(
                    "prod 환경에서 LOG_ALL_REQUESTS=true — 로그 비용이 증가합니다. "
                    "LOG_ALL_REQUESTS=false 설정을 강력 권장합니다."
                )
        return self

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"

    @property
    def is_prod(self) -> bool:
        return self.app_env == "prod"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """프로세스 수명 동안 Settings 인스턴스를 한 번만 생성."""
    return Settings()
