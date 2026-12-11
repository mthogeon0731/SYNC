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
    # 기본값은 prod — 배포 환경에서 APP_ENV가 빠져도 문서 경로·DEV_MODE가 열리지 않게 한다. 로컬은 .env에 APP_ENV=dev를 적는다
    app_env: Literal["dev", "staging", "prod"] = "prod"

    # ── 필수 외부 서비스 키 ─────────────────────────────────────────
    openai_api_key: str
    supabase_url: str
    supabase_key: str
    supabase_jwt_secret: str = ""   # HS256 서명 프로젝트에서만 필요 — 비어 있으면 HS256 토큰은 거부(ES256·RS256은 JWKS로 검증)
    serper_api_key: str = ""

    # ── CORS ────────────────────────────────────────────────────────
    allowed_origins: list[str] = ["http://localhost:3000"]

    # ── AI / 검색 튜닝 ──────────────────────────────────────────────
    serper_timeout: float = 5.0
    serper_results: int = 3
    ai_model: str = "gpt-6-luna"
    # gpt-6 계열 추론 강도. "none"일 때만 temperature 지정이 허용됨(그 외 값 + temperature → 400, 2026-11 실측).
    # 비추론 모델(gpt-4o-mini 등)로 되돌릴 때는 두 값을 모두 ""로 설정해 reasoning_effort 전송을 끈다.
    ai_reasoning_effort: str = "none"          # 대화형 경로(파싱·넛지·추천·리포트) — 지연 최소화
    ai_distill_reasoning_effort: str = "low"   # 백그라운드 증류 — 지연 무관, 기억 품질 우선
    schedule_history_limit: int = 8
    openai_max_concurrent: int = 20   # 프로세스당 OpenAI 동시 호출 상한 — 대화형 4/5, 백그라운드 증류 1/5로 나눠 쓴다 (services.ai)
    openai_queue_wait_sec: float = 8.0  # 요청 경로의 OpenAI 호출이 자리를 기다리는 최대 시간 — 넘으면 503 + Retry-After

    # ── 과부하 차단 ─────────────────────────────────────────────────
    # 동시에 처리 중인 요청 수 상한 — 넘으면 새 요청은 줄 세우지 않고 바로 503 (core.middleware.InFlightLimitMiddleware).
    # 받은 요청의 최악 대기 ≈ 이 값 ÷ 초당 처리량. 서버 사양을 바꾸면 Railway 지표의 CPU·응답 시간을 보고 조정한다
    max_in_flight: int = 200

    # ── Redis (Rate Limiter) ────────────────────────────────────────
    # 미설정 시 인메모리 모드(단일 워커 전용)로 동작
    redis_url: str = ""

    # ── Rate Limit ──────────────────────────────────────────────────
    rate_limit_insight: int = 10
    rate_limit_report: int = 3
    rate_limit_default: int = 60
    rate_limit_window_sec: int = 60
    # 사용자(계정) 기준 일일 상한 — IP를 바꿔도 계정 하나가 쓸 수 있는 OpenAI·Tmap 호출 수를 묶는다 (app.core.limits)
    rate_limit_ai_daily: int = 300
    rate_limit_tmap_daily: int = 600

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

    # ── Google Calendar OAuth2 ─────────────────────────────────────
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/calendar/callback"

    # ── Cron Job 보안 ──────────────────────────────────────────────
    cron_secret: str = ""

    # ── 개발 편의 ───────────────────────────────────────────────────
    dev_mode: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        # 검증 실패 시 오류 메시지(로그)에 환경변수 값이 찍히지 않도록 — 비밀값 일부 노출 방지
        hide_input_in_errors=True,
    )

    @model_validator(mode="after")
    def _validate_prod_requirements(self) -> "Settings":
        """prod 환경 보안 필수 값 검증."""
        # 인증 우회(DEV_MODE)는 로컬 개발에서만 — staging 등에서 잘못 켜진 조합을 기동 단계에서 차단
        if self.dev_mode and self.app_env != "dev":
            raise ValueError("DEV_MODE는 APP_ENV=dev에서만 사용할 수 있습니다.")
        if self.app_env == "prod":
            if not self.supabase_jwt_secret:
                # 시크릿이 없으면 auth.py가 HS256 토큰을 거부(fail-closed)하므로 위조 경로가 없음 → 기동은 허용
                _cfg_logger.warning(
                    "SUPABASE_JWT_SECRET 미설정 — HS256 토큰은 거부하고 JWKS(ES256/RS256)로만 검증합니다."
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
