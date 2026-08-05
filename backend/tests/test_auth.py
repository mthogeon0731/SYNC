"""app/core/auth.py JWT 검증 분기 테스트 (HS256 경로).

ES256 분기는 Supabase JWKS 엔드포인트 네트워크 호출이 필요해 단위 테스트 범위에서 제외.
"""
import sys
import os
import time

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import jwt as pyjwt
import pytest
from fastapi import HTTPException

from app.core.auth import _decode_jwt
from app.core.config import get_settings

# 로컬 .env의 실제 시크릿(dev에서는 보통 빈 문자열)에 테스트가 결합되지 않도록
# 테스트 전용 고정 시크릿으로 덮어쓴다. get_settings()는 lru_cache 싱글턴이므로
# 이 모듈이 import되는 시점에 한 번만 덮어써도 이후 모든 테스트에 적용된다.
_TEST_SECRET = "pytest-only-fixed-secret-32-bytes-min"
get_settings().supabase_jwt_secret = _TEST_SECRET
_SECRET = _TEST_SECRET
_AUDIENCE = "authenticated"


def _make_token(*, sub="user-123", aud=_AUDIENCE, secret=_SECRET, exp_delta=3600):
    payload = {"sub": sub, "aud": aud, "exp": int(time.time()) + exp_delta}
    return pyjwt.encode(payload, secret, algorithm="HS256")


def test_valid_token_decodes_with_correct_sub():
    token = _make_token(sub="user-abc")
    payload = _decode_jwt(token)
    assert payload["sub"] == "user-abc"


def test_expired_token_rejected():
    token = _make_token(exp_delta=-60)  # 1분 전에 만료
    with pytest.raises(HTTPException) as exc_info:
        _decode_jwt(token)
    assert exc_info.value.status_code == 401


def test_wrong_signature_rejected():
    token = _make_token(secret=_SECRET + "-tampered")
    with pytest.raises(HTTPException) as exc_info:
        _decode_jwt(token)
    assert exc_info.value.status_code == 401


def test_wrong_audience_rejected():
    token = _make_token(aud="not-authenticated")
    with pytest.raises(HTTPException) as exc_info:
        _decode_jwt(token)
    assert exc_info.value.status_code == 401


def test_malformed_token_rejected():
    with pytest.raises(HTTPException) as exc_info:
        _decode_jwt("this-is-not-a-jwt")
    assert exc_info.value.status_code == 401
