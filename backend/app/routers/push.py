"""Web Push 구독 관리 라우터."""
from __future__ import annotations

import logging
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from app.core.auth import CurrentUserDep
from app.core.config import get_settings
from app.core.deps import RepoDep
from app.services.push import send_push_to_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/push")

# 서버가 endpoint로 직접 POST하므로 브라우저 Push 서비스만 허용 (내부망 SSRF 차단)
# Chromium 계열=FCM, Firefox=Mozilla, Safari=Apple, Edge=WNS (그 외 서비스는 422 — 필요 시 목록에 추가)
_PUSH_HOSTS = {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"}
_PUSH_HOST_SUFFIXES = (".notify.windows.com",)


_MAX_SUBSCRIPTIONS = 20  # 사용자당 구독 기기 수 — 넛지마다 구독 수만큼 외부 POST가 나가므로 상한을 둔다


class SubscribeRequest(BaseModel):
    endpoint: str = Field(max_length=1000)
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)

    @field_validator("endpoint")
    @classmethod
    def _known_push_service(cls, v: str) -> str:
        url = urlsplit(v)
        host = url.hostname or ""
        if url.scheme != "https" or not (host in _PUSH_HOSTS or host.endswith(_PUSH_HOST_SUFFIXES)):
            raise ValueError("지원하지 않는 Push endpoint입니다.")
        return v


@router.get("/vapid-public-key")
async def get_vapid_public_key():
    """프론트엔드가 구독 생성 시 사용할 VAPID 공개키 반환."""
    cfg = get_settings()
    if not cfg.vapid_public_key:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Push 미설정")
    return {"public_key": cfg.vapid_public_key}


@router.post("/subscribe", status_code=status.HTTP_201_CREATED)
async def subscribe(req: SubscribeRequest, repo: RepoDep, user_id: CurrentUserDep):
    """브라우저 Push 구독 정보를 저장."""
    try:
        existing = await repo.get_push_subscriptions(user_id=user_id)
    except Exception:
        logger.exception("Push 구독 조회 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="구독 저장 실패")
    if len(existing) >= _MAX_SUBSCRIPTIONS and all(s.get("endpoint") != req.endpoint for s in existing):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="알림을 받을 수 있는 기기 수를 넘었습니다. 쓰지 않는 기기의 알림을 끈 뒤 다시 시도해 주세요.")
    try:
        await repo.upsert_push_subscription(
            user_id=user_id,
            endpoint=req.endpoint,
            p256dh=req.p256dh,
            auth=req.auth,
        )
    except Exception:
        logger.exception("Push 구독 저장 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="구독 저장 실패")
    return {"message": "구독 완료"}


@router.delete("/unsubscribe", status_code=status.HTTP_200_OK)
async def unsubscribe(req: SubscribeRequest, repo: RepoDep, user_id: CurrentUserDep):
    """브라우저 Push 구독 해제."""
    try:
        await repo.delete_push_subscription(user_id=user_id, endpoint=req.endpoint)
    except Exception:
        logger.exception("Push 구독 해제 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="구독 해제 실패")
    return {"message": "구독 해제 완료"}


@router.post("/test", status_code=status.HTTP_200_OK)
async def test_push(repo: RepoDep, user_id: CurrentUserDep):
    """현재 유저의 모든 구독 디바이스로 테스트 푸시 전송.

    프론트엔드 버튼에서 직접 호출하여 Push 파이프라인 E2E 검증용.
    구독 없음 → 400, VAPID 미설정 → 503, 전 구독 전송 실패 → 502.
    """
    cfg = get_settings()
    if not cfg.vapid_private_key:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="VAPID 키가 설정되지 않았습니다.")

    subscriptions = await repo.get_push_subscriptions(user_id=user_id)
    if not subscriptions:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="등록된 Push 구독이 없습니다. 먼저 알림을 허용해 주세요.")

    try:
        sent = await send_push_to_user(
            repo=repo,
            user_id=user_id,
            title="SYNC 테스트 알림 🔔",
            body="Push 파이프라인이 정상 작동합니다.",
        )
    except Exception:
        logger.exception("테스트 Push 전송 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Push 전송 실패")

    # E2E 검증용이므로 전부 실패(VAPID 불일치·구독 만료 등)를 성공으로 응답하지 않음
    if sent == 0:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail="모든 구독 기기로 Push 전송에 실패했습니다.")

    return {"message": "테스트 Push 전송 완료", "sent_to": sent}
