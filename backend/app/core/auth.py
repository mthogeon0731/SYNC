"""JWT 인증 (Supabase Auth 연동) + DEV_MODE 우회.

구현 전략:
- prod: Authorization: Bearer <token> → Supabase JWT 검증
        ES256 (신규 프로젝트): JWKS 공개키로 검증
        HS256 (구형 프로젝트): supabase_jwt_secret으로 검증
- dev : DEV_MODE=true → 환경변수 기반 우회, 더미 user_id 반환
"""
from __future__ import annotations

import json
import logging
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False)
_DEV_USER_ID = "00000000-0000-0000-0000-000000000000"

# JWKS 공개키 캐시: kid → 공개키 객체 (프로세스 수명 동안 유지)
_jwks_cache: dict[str, object] = {}


def _get_ec_public_key(kid: str, supabase_url: str) -> object:
    """Supabase JWKS 엔드포인트에서 ES256 공개키를 가져와 캐시."""
    if kid in _jwks_cache:
        return _jwks_cache[kid]

    import requests
    from jwt.algorithms import ECAlgorithm

    url = f"{supabase_url}/auth/v1/.well-known/jwks.json"
    resp = requests.get(url, timeout=5)
    resp.raise_for_status()

    for jwk in resp.json().get("keys", []):
        _jwks_cache[jwk["kid"]] = ECAlgorithm.from_jwk(json.dumps(jwk))

    if kid not in _jwks_cache:
        raise ValueError(f"kid={kid} 공개키를 찾을 수 없습니다.")

    return _jwks_cache[kid]


def _decode_jwt(token: str) -> dict:
    """Supabase JWT 검증 — ES256/HS256 자동 감지."""
    import base64
    import jwt as pyjwt
    from jwt.exceptions import PyJWTError

    # 헤더에서 alg, kid 추출
    try:
        seg = token.split(".")[0]
        seg += "=" * (4 - len(seg) % 4)
        header = json.loads(base64.urlsafe_b64decode(seg))
    except Exception as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, detail="잘못된 토큰 형식입니다."
        ) from exc

    alg = header.get("alg", "HS256")
    kid = header.get("kid")
    cfg = get_settings()

    try:
        if alg == "ES256" and kid:
            key = _get_ec_public_key(kid, cfg.supabase_url)
            return pyjwt.decode(token, key, algorithms=["ES256"], audience="authenticated")
        else:
            return pyjwt.decode(
                token, cfg.supabase_jwt_secret, algorithms=["HS256"], audience="authenticated"
            )
    except PyJWTError as exc:
        logger.warning("JWT 검증 실패: %s", exc)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="유효하지 않거나 만료된 인증 토큰입니다.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def get_current_user(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(_bearer)
    ] = None,
) -> str:
    """인증된 user_id 반환. DEV_MODE에서는 더미 ID로 우회.

    DEV_MODE 활성화 방법 (.env):
        APP_ENV=dev
        DEV_MODE=true

    ⚠️  prod 환경에서 DEV_MODE=true 설정 시 앱 기동 자체가 차단됩니다.
        (config.py의 model_validator가 시작 시점에 강제 검증)
    """
    cfg = get_settings()

    # ── DEV_MODE: 환경변수 기반 우회 (prod에서는 config 단계에서 차단) ──
    if cfg.dev_mode:
        logger.warning(
            "⚠️  DEV_MODE 활성화 — 인증 우회 중 (user_id=%s). "
            "프로덕션 배포 전 DEV_MODE=false 확인 필수.",
            _DEV_USER_ID,
        )
        request.state.user_id = _DEV_USER_ID
        return _DEV_USER_ID

    # ── PROD: 정상 JWT 검증 ───────────────────────────────────────────
    if credentials is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="인증 토큰이 필요합니다.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = _decode_jwt(credentials.credentials)
    user_id: str = payload.get("sub", "")
    if not user_id:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="토큰에 사용자 정보가 없습니다.",
        )

    request.state.user_id = user_id
    return user_id


CurrentUserDep = Annotated[str, Depends(get_current_user)]
