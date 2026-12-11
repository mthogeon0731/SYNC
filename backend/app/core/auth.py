"""JWT 인증 (Supabase Auth 연동) + DEV_MODE 우회.

구현 전략:
- prod: Authorization: Bearer <token> → Supabase JWT 검증
        ES256/RS256 (비대칭 서명키): JWKS 공개키로 검증
        HS256 (구형 프로젝트): supabase_jwt_secret으로 검증
- dev : APP_ENV=dev + DEV_MODE=true → 환경변수 기반 우회, 더미 user_id 반환
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from functools import lru_cache
from typing import Annotated

from cachetools import TTLCache
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False)
_DEV_USER_ID = "00000000-0000-0000-0000-000000000000"
_LEEWAY_SEC = 30  # 서버 시계가 Supabase보다 늦어도 막 발급된 토큰(iat)이 401 나지 않도록
# PyJWT는 exp가 있을 때만 만료를 검사한다 — 만료 없는 토큰이 통과하지 않도록 필수로 요구한다
_REQUIRED_CLAIMS = ("exp", "sub", "aud")

# 검증을 통과한 토큰의 결과를 잠깐 기억한다: sha256(토큰) → (user_id, exp).
# 화면 하나가 같은 토큰으로 요청을 여러 번 보내는데, 매번 스레드로 넘겨 서명을 다시 확인하는 데 요청당 CPU의 약 1/6이 들었다(2026-11 실측).
# 서명·aud·필수 클레임은 토큰이 같으면 결과가 같고, 만료는 기억한 exp로 매번 다시 본다. 키 폐기 반영은 JWKS 캐시(10분)보다 최대 60초 늦어질 뿐이다.
# 통과한 토큰만 넣으므로 가짜 토큰으로 채울 수 없고, 토큰 원문은 두지 않는다(해시만).
_VERIFIED: TTLCache[bytes, tuple[str, float]] = TTLCache(maxsize=10_000, ttl=60)


@lru_cache(maxsize=1)
def _jwks_client(supabase_url: str):
    """Supabase JWKS 클라이언트 — 키 세트 10분 캐시(폐기 키 반영), EC·RSA 혼합 세트 처리.

    조회 실패·미등록 kid는 PyJWTError 계열 예외로 올라와 401로 변환된다.
    """
    import ssl

    import certifi
    from jwt import PyJWKClient

    return PyJWKClient(
        f"{supabase_url}/auth/v1/.well-known/jwks.json",
        lifespan=600,
        timeout=5,
        # urllib 기본 UA(Python-urllib)는 일부 WAF에서 403 처리되므로 명시
        headers={"User-Agent": "SYNC-LifeOS/1.0"},
        # urllib 기본은 OS 인증서 저장소라 환경(Windows 지연 루트 등록·macOS python.org 빌드)에 따라
        # 검증이 실패할 수 있음 → 기존 requests·httpx와 같은 certifi 번들로 고정
        ssl_context=ssl.create_default_context(cafile=certifi.where()),
    )


def _decode_jwt(token: str) -> dict:
    """Supabase JWT 검증 — ES256·RS256(JWKS)/HS256 자동 감지."""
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
        if alg in ("ES256", "RS256") and kid:
            try:
                signing_key = _jwks_client(cfg.supabase_url).get_signing_key(kid)
            except PyJWTError:
                raise
            except Exception as exc:
                # 응답 도중 연결 끊김·비JSON 본문은 PyJWKClient가 감싸지 않아 500이 되므로 401 경로로 통일
                raise PyJWTError(f"JWKS 조회 실패: {exc!r}") from exc
            # 허용 alg를 키 자신의 알고리즘으로 고정 (헤더 alg 조작에 의한 혼동 방지)
            return pyjwt.decode(
                token, signing_key, algorithms=[signing_key.algorithm_name],
                audience="authenticated", leeway=_LEEWAY_SEC,
                options={"require": list(_REQUIRED_CLAIMS)},
            )
        else:
            # 빈 시크릿이면 PyJWT가 경고만 내고 서명을 통과시켜 누구나 토큰을 위조할 수 있음
            if not cfg.supabase_jwt_secret:
                logger.warning("SUPABASE_JWT_SECRET 미설정 — HS256 토큰 거부")
                raise HTTPException(
                    status.HTTP_401_UNAUTHORIZED,
                    detail="유효하지 않거나 만료된 인증 토큰입니다.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            return pyjwt.decode(
                token, cfg.supabase_jwt_secret, algorithms=["HS256"],
                audience="authenticated", leeway=_LEEWAY_SEC,
                options={"require": list(_REQUIRED_CLAIMS)},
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

    # ── DEV_MODE: APP_ENV=dev에서만 우회 (staging·prod에서는 무시하고 JWT 검증) ──
    if cfg.dev_mode and cfg.is_dev:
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

    token_key = hashlib.sha256(credentials.credentials.encode()).digest()
    verified = _VERIFIED.get(token_key)
    if verified and verified[1] > time.time():
        request.state.user_id = verified[0]
        return verified[0]

    # JWKS 조회(동기 HTTP)가 이벤트 루프를 멈추지 않도록 스레드에서 검증
    payload = await asyncio.to_thread(_decode_jwt, credentials.credentials)
    user_id: str = payload.get("sub", "")
    if not user_id:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="토큰에 사용자 정보가 없습니다.",
        )

    _VERIFIED[token_key] = (user_id, float(payload["exp"]))
    request.state.user_id = user_id
    return user_id


CurrentUserDep = Annotated[str, Depends(get_current_user)]
