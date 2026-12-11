"""Web Push 알림 전송 서비스 (VAPID / pywebpush)."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
)
from pywebpush import WebPushException, webpush

from app.core.config import get_settings
from app.db.repository import ScheduleRepository

logger = logging.getLogger(__name__)

# pywebpush는 동기 HTTP(구독마다 최대 10초)다. 기본 스레드풀은 JWT 검증도 함께 쓰므로, 푸시 서버가 느려지면
# 인증이 필요한 모든 요청이 그 뒤에서 기다리게 된다 → 푸시는 전용 풀에서만 돌린다 (넘치는 전송은 풀 안에서 줄을 선다)
_PUSH_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="webpush")


@lru_cache(maxsize=1)  # 키 변환(EC 연산)은 값이 같으면 결과가 같다 — 푸시마다 이벤트 루프에서 다시 계산하지 않는다
def _to_der_b64(b64_private_key: str) -> str:
    """URL-safe base64 raw 32-byte key → base64url(DER).

    pywebpush 신버전의 Vapid.from_string()은 from_der()를 호출하며
    b64urldecode(key) 후 load_der_private_key()를 실행한다.
    따라서 base64url(DER_bytes) 형식으로 전달해야 한다.
    """
    raw = base64.urlsafe_b64decode(b64_private_key + "==")
    private_key = ec.derive_private_key(
        int.from_bytes(raw, "big"), ec.SECP256R1(), default_backend()
    )
    der_bytes = private_key.private_bytes(
        Encoding.DER, PrivateFormat.TraditionalOpenSSL, NoEncryption()
    )
    return base64.urlsafe_b64encode(der_bytes).rstrip(b"=").decode()


async def send_push(*, endpoint: str, p256dh: str, auth: str, title: str, body: str) -> bool:
    """단일 구독에 Web Push 전송.

    Returns True on success, raises WebPushException(404/410) on expired subscription.
    pywebpush는 동기 함수 → asyncio.to_thread로 이벤트 루프 블로킹 방지.
    """
    cfg = get_settings()
    if not cfg.vapid_private_key:
        logger.warning("VAPID_PRIVATE_KEY 미설정 — Push 전송 스킵")
        return False

    subscription_info = {
        "endpoint": endpoint,
        "keys": {"p256dh": p256dh, "auth": auth},
    }
    payload = json.dumps({"title": title, "body": body})
    der_key = _to_der_b64(cfg.vapid_private_key)

    def _send_sync():
        webpush(
            subscription_info=subscription_info,
            data=payload,
            vapid_private_key=der_key,
            vapid_claims={"sub": cfg.vapid_subject},
            # 기본 ttl=0은 기기가 오프라인이면 즉시 폐기 → 미팅 시작(넛지 15분 후)까지 보관
            ttl=900,
            # 기본 timeout=None은 무기한 대기로 to_thread 스레드풀을 점유
            timeout=10,
            # 안드로이드 Doze 등 절전 상태에서도 지연 없이 전달
            headers={"Urgency": "high"},
        )

    try:
        await asyncio.get_running_loop().run_in_executor(_PUSH_POOL, _send_sync)
        return True
    except WebPushException as exc:
        # requests.Response는 4xx/5xx에서 bool 값이 False라 `is not None`으로 판별해야 함
        status = exc.response.status_code if exc.response is not None else None
        if status in (404, 410):
            # 브라우저가 구독을 취소·만료함(FCM은 404) → 호출자가 DB에서 삭제
            raise
        logger.warning("Push 전송 실패 | status=%s error=%s endpoint=%.50s", status, exc, endpoint)
        return False


async def send_push_to_user(
    *,
    repo: ScheduleRepository,
    user_id: str,
    title: str,
    body: str,
) -> int:
    """유저의 모든 구독에 Push 전송하고 성공 건수를 반환. 만료된 구독(404/410)은 자동 삭제."""
    subscriptions = await repo.get_push_subscriptions(user_id=user_id)
    if not subscriptions:
        return 0

    async def _push_one(sub: dict) -> bool:
        try:
            return await send_push(
                endpoint=sub["endpoint"],
                p256dh=sub["p256dh"],
                auth=sub["auth"],
                title=title,
                body=body,
            )
        except WebPushException:
            # 404/410 — 만료된 구독 DB 삭제
            try:
                await repo.delete_push_subscription(user_id=user_id, endpoint=sub["endpoint"])
                logger.info("만료 구독 삭제 | user_id=%s endpoint=%.50s", user_id, sub["endpoint"])
            except Exception:
                logger.exception("만료 구독 삭제 실패 | user_id=%s", user_id)
        except Exception:
            logger.exception("Push 전송 예외 | user_id=%s endpoint=%.50s", user_id, sub["endpoint"])
        return False

    return sum(await asyncio.gather(*[_push_one(s) for s in subscriptions]))
