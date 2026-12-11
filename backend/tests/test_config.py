# 설정(config.py) 기동 검증 테스트 — prod 빈 JWT 시크릿 허용, DEV_MODE 차단, 오류 메시지에 설정값 미노출
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from pydantic import ValidationError

from app.core.config import Settings

_FAKE_SECRET = "pytest-fake-secret-must-not-leak"
# _env_file=None: 로컬 .env 내용과 무관하게 아래 값만으로 검증한다
_BASE = dict(
    _env_file=None,
    openai_api_key=_FAKE_SECRET,
    supabase_url="https://example.supabase.co",
    supabase_key=_FAKE_SECRET,
)


def test_prod_starts_without_jwt_secret():
    """ES256(JWKS) 프로젝트는 JWT 시크릿 없이 prod로 기동할 수 있어야 한다."""
    cfg = Settings(**_BASE, app_env="prod", supabase_jwt_secret="", dev_mode=False, log_all_requests=False)
    assert cfg.is_prod


def test_dev_mode_rejected_in_prod_without_echoing_values():
    """인증 우회(DEV_MODE)는 prod에서 기동 거부, 그 오류 메시지에 설정값(비밀값)이 찍히면 안 된다."""
    with pytest.raises(ValidationError) as exc:
        Settings(**_BASE, app_env="prod", dev_mode=True)
    msg = str(exc.value)
    assert "DEV_MODE" in msg
    assert "input_value" not in msg
    assert _FAKE_SECRET not in msg
