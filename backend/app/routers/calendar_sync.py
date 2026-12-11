"""Google Calendar OAuth2 연동 및 일정 동기화 라우터.

엔드포인트:
  GET  /api/calendar/status     → 연동 상태 확인
  GET  /api/calendar/auth-url   → Google OAuth2 인증 URL 반환
  GET  /api/calendar/callback   → OAuth2 코드 교환 + 토큰 저장 (Google redirect)
  POST /api/calendar/sync       → Google 캘린더 → SYNC 일정 import
  DELETE /api/calendar/disconnect → 연동 해제

OAuth2 흐름:
  1. 프론트엔드 → GET /api/calendar/auth-url (JWT 인증 필요)
  2. 백엔드 → state(=user_id·만료시각 HMAC 서명, 10분 유효) 포함 Google OAuth URL 반환
  3. 프론트엔드 → 해당 URL 브라우저 열기
  4. 사용자 승인 → Google → GET /api/calendar/callback?code=...&state=...
  5. 백엔드 → 코드 교환 → 토큰 저장 → 프론트엔드 /settings?google=connected 리다이렉트
     (거부 시 ?google=denied, 그 밖의 실패는 ?google=error)
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, status
from fastapi.responses import RedirectResponse

from app.core.auth import CurrentUserDep
from app.core.config import get_settings
from app.core.deps import HttpDep, RepoDep
from app.services.graph import project_schedules
from app.utils.time import format_time

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/calendar", tags=["calendar"])

# ── Google OAuth2 상수 ────────────────────────────────────────────────
_GOOGLE_AUTH_URL  = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GOOGLE_CAL_URL   = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
_SCOPES           = "https://www.googleapis.com/auth/calendar.readonly"
_STATE_TTL_SEC    = 600  # state 유효시간 10분 — 동의 화면을 마칠 시간만 허용해 유출·피싱 링크의 재사용 창을 제한
_KST              = timezone(timedelta(hours=9))  # schedules의 date/hour와 넛지 스케줄러는 KST 기준

# Google 이벤트 colorId → SYNC 카테고리 매핑
_COLOR_TO_CATEGORY: dict[str, str] = {
    "1":  "업무",   # Lavender
    "2":  "업무",   # Sage
    "3":  "학업",   # Grape
    "4":  "여가",   # Flamingo
    "5":  "업무",   # Banana
    "6":  "운동",   # Tangerine
    "7":  "학업",   # Peacock
    "8":  "업무",   # Graphite
    "9":  "업무",   # Blueberry
    "10": "운동",   # Basil
    "11": "식사",   # Tomato
}
_DEFAULT_CATEGORY = "업무"


# ── state 서명 (HMAC-SHA256) ──────────────────────────────────────────
def _make_state(user_id: str, secret: str) -> str:
    """user_id와 만료시각을 HMAC 서명하여 state 파라미터로 변환."""
    # 만료가 없으면 같은 user_id의 state가 영구히 유효해 한 번 유출된 링크로 계속 계정 연결이 가능함
    payload = json.dumps({"uid": user_id, "exp": int(time.time()) + _STATE_TTL_SEC}).encode()
    sig = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    raw = json.dumps({"p": payload.decode(), "s": sig})
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _verify_state(state: str, secret: str) -> str | None:
    """state 파라미터 검증 후 user_id 반환. 위조·만료 시 None."""
    try:
        raw  = json.loads(base64.urlsafe_b64decode(state.encode()).decode())
        payload_str = raw["p"]
        sig_expected = hmac.new(secret.encode(), payload_str.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig_expected, raw["s"]):
            return None
        payload = json.loads(payload_str)
        if time.time() > payload["exp"]:  # exp가 없는 이전 형식 state는 KeyError → None
            return None
        return payload["uid"]
    except Exception:
        return None


# ── Google 이벤트 → SYNC 일정 변환 ───────────────────────────────────
def _clean_text(value: object, limit: int) -> str:
    """외부에서 온 문자열을 한 줄로 — 줄바꿈·탭·제어문자를 공백 한 칸으로 줄이고 limit자에서 자른다.

    이모지를 잇는 ZWJ(U+200D)는 남긴다 — 지우면 가족·직업 이모지가 낱개로 쪼개진다.
    """
    text = "".join(ch if ch.isprintable() or ch == "\u200d" else " " for ch in str(value or ""))
    return " ".join(text.split())[:limit]


def _parse_event(event: dict, user_id: str) -> dict | None:
    """Google Calendar 이벤트를 SYNC schedules 레코드로 변환.

    종일 이벤트(start.date만 있는 경우)는 None 반환하여 스킵.
    내가 거절한 회의·부재중·집중시간·근무 위치 이벤트도 실제 일정이 아니므로 None(스킵, skipped_allday로 집계).
    """
    # 가져오면 미팅 준비 넛지와 상대 이름 외부 검색이 불필요하게 실행되므로 제외
    if event.get("eventType") in ("outOfOffice", "focusTime", "workingLocation"):
        return None
    if any(a.get("self") and a.get("responseStatus") == "declined" for a in event.get("attendees") or []):
        return None

    start = event.get("start", {})
    end   = event.get("end", {})

    start_dt_str = start.get("dateTime")
    end_dt_str   = end.get("dateTime")

    # 종일 이벤트 스킵
    if not start_dt_str or not end_dt_str:
        return None

    try:
        # 캘린더 시간대(UTC·해외 등)와 무관하게 KST로 변환 — 그대로 쓰면 date·hour가 시차만큼 어긋남
        start_dt = datetime.fromisoformat(start_dt_str).astimezone(_KST)
        end_dt   = datetime.fromisoformat(end_dt_str).astimezone(_KST)
    except ValueError:
        return None

    hour     = start_dt.hour + start_dt.minute / 60.0
    duration = round((end_dt - start_dt).total_seconds() / 3600, 4)

    # 0분 이하 또는 24시간 초과 이벤트 스킵
    if duration <= 0 or duration > 24:
        return None

    # 제목·장소·참석자 이름은 초대를 보낸 제3자가 쓴 글이다 — 푸시 제목·AI 프롬프트·증류로 흘러가므로 한 줄로 펴고 길이를 묶는다
    title    = _clean_text(event.get("summary"), 300) or "(제목 없음)"
    location = _clean_text(event.get("location"), 200) or None

    # 참석자에서 본인(organizer)·회의실(resource) 제외하고 첫 번째 참석자를 with_who로
    # (이메일만 있는 참석자는 쓰지 않음 — with_who는 인물 검색(Serper)·AI 프롬프트로 외부 전송되므로 제3자 이메일 노출 방지)
    attendees = event.get("attendees") or []
    with_who  = None
    for a in attendees:
        if not a.get("self") and not a.get("resource") and (name := _clean_text(a.get("displayName"), 100)):
            with_who = name
            break

    category = _COLOR_TO_CATEGORY.get(str(event.get("colorId", "")), _DEFAULT_CATEGORY)

    date_str  = start_dt.strftime("%Y-%m-%d")
    # format_time(반올림) 사용 — int() 절사는 부동소수 오차로 '10:00 - 10:49'처럼 1분 작게 표시됨
    time_str  = f"{format_time(hour)} - {format_time(hour + duration)}"

    return {
        "user_id":  user_id,
        "date":     date_str,
        "title":    title,
        "hour":     hour,
        "duration": duration,
        "location": location,
        "with_who": with_who,
        "category": category,
        "time_str": time_str,
        "google_event_id": event.get("id"),
    }


# ── 토큰 갱신 ─────────────────────────────────────────────────────────
async def _refresh_access_token(http: HttpDep, refresh_token: str) -> dict | None:
    """refresh_token으로 새 access_token 발급. 실패 시 None."""
    cfg = get_settings()
    try:
        res = await http.post(
            _GOOGLE_TOKEN_URL,
            data={
                "client_id":     cfg.google_client_id,
                "client_secret": cfg.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type":    "refresh_token",
            },
        )
        if res.status_code != 200:
            logger.warning("토큰 갱신 실패 | status=%d", res.status_code)
            return None
        return res.json()
    except Exception:
        logger.exception("토큰 갱신 중 오류")
        return None


# ── 유효한 access_token 반환 (자동 갱신 포함) ────────────────────────
async def _get_valid_token(http: HttpDep, repo: RepoDep, user_id: str) -> str:
    """저장된 토큰을 반환. 만료 시 자동 갱신 후 DB 업데이트."""
    tokens = await repo.get_google_tokens(user_id=user_id)
    if not tokens:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Google Calendar 연동이 필요합니다.")

    # 만료 여부 확인 (5분 여유)
    expiry_str = tokens.get("token_expiry")
    if expiry_str:
        expiry = datetime.fromisoformat(expiry_str)
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        remaining = (expiry - datetime.now(tz=timezone.utc)).total_seconds()
        if remaining < 300:
            refreshed = await _refresh_access_token(http, tokens["refresh_token"])
            if not refreshed:
                raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Google 인증이 만료되었습니다. 재연동이 필요합니다.")
            new_expiry = datetime.now(tz=timezone.utc).replace(microsecond=0)
            from datetime import timedelta
            new_expiry += timedelta(seconds=refreshed.get("expires_in", 3600))
            await repo.save_google_tokens(
                user_id=user_id,
                access_token=refreshed["access_token"],
                refresh_token=tokens["refresh_token"],
                token_expiry=new_expiry.isoformat(),
            )
            return refreshed["access_token"]

    return tokens["access_token"]


# ── 엔드포인트 ────────────────────────────────────────────────────────

@router.get("/status")
async def get_calendar_status(repo: RepoDep, user_id: CurrentUserDep) -> dict:
    """Google Calendar 연동 상태 확인."""
    tokens = await repo.get_google_tokens(user_id=user_id)
    return {"connected": tokens is not None}


@router.get("/auth-url")
async def get_auth_url(user_id: CurrentUserDep) -> dict:
    """Google OAuth2 인증 URL 반환. 프론트엔드는 같은 탭에서 이 URL로 이동 (콜백이 설정 화면으로 되돌림)."""
    cfg = get_settings()
    if not cfg.google_client_id:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Google Calendar 연동이 설정되지 않았습니다. 관리자에게 문의하세요.",
        )

    state = _make_state(user_id, cfg.google_client_secret)
    params = {
        "client_id":     cfg.google_client_id,
        "redirect_uri":  cfg.google_redirect_uri,
        "response_type": "code",
        "scope":         _SCOPES,
        "access_type":   "offline",   # refresh_token 발급
        "prompt":        "consent",   # 항상 refresh_token 재발급 (재연동 시 필요)
        "state":         state,
    }
    return {"url": f"{_GOOGLE_AUTH_URL}?{urlencode(params)}"}


def _settings_redirect(result: str) -> RedirectResponse:
    """OAuth 결과를 설정 화면으로 전달 — settings/page.tsx가 ?google=connected|denied|error를 읽는다."""
    # 프론트 주소는 CORS 허용 목록 첫 항목 — 하드코딩된 localhost 대신 배포 환경 설정을 따름
    return RedirectResponse(
        url=f"{get_settings().allowed_origins[0]}/settings?google={result}",
        status_code=302,
    )


@router.get("/callback")
async def oauth_callback(
    repo:  RepoDep,
    http:  HttpDep,
    # 동의 거부 시 Google은 code 없이 error만 보냄 — 필수로 두면 핸들러 진입 전 422 JSON이 노출됨
    code:  str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> RedirectResponse:
    """Google OAuth2 콜백 — 코드 교환 후 토큰 저장. 모든 결과는 설정 화면으로 리다이렉트."""
    cfg = get_settings()

    # 에러 처리 (사용자가 거부한 경우)
    if error:
        logger.warning("Google OAuth 거부 | error=%s", error)
        return _settings_redirect("denied")

    # state 검증 → user_id 복원 (state·code 누락도 비정상 콜백으로 거부)
    user_id = _verify_state(state, cfg.google_client_secret) if state else None
    if not user_id or not code:
        logger.warning("Google OAuth 콜백 거부 — state 위조·만료 또는 code 누락")
        return _settings_redirect("error")

    # 코드 → 토큰 교환
    try:
        res = await http.post(
            _GOOGLE_TOKEN_URL,
            data={
                "code":          code,
                "client_id":     cfg.google_client_id,
                "client_secret": cfg.google_client_secret,
                "redirect_uri":  cfg.google_redirect_uri,
                "grant_type":    "authorization_code",
            },
        )
        if res.status_code != 200:
            logger.error("토큰 교환 실패 | status=%d body=%s", res.status_code, res.text[:200])
            return _settings_redirect("error")
        token_data = res.json()
    except Exception:
        logger.exception("토큰 교환 중 오류 | user_id=%s", user_id)
        return _settings_redirect("error")

    # 만료 시각 계산
    from datetime import timedelta
    expires_in = token_data.get("expires_in", 3600)
    expiry     = (datetime.now(tz=timezone.utc) + timedelta(seconds=expires_in)).isoformat()

    # access_token 누락(KeyError)·DB 저장 실패도 500 대신 설정 화면 오류 배너로
    try:
        await repo.save_google_tokens(
            user_id=user_id,
            access_token=token_data["access_token"],
            refresh_token=token_data.get("refresh_token"),
            token_expiry=expiry,
        )
    except Exception:
        logger.exception("Google 토큰 저장 실패 | user_id=%s", user_id)
        return _settings_redirect("error")

    logger.info("Google Calendar 연동 완료 | user_id=%s", user_id)
    return _settings_redirect("connected")


@router.post("/sync")
async def sync_calendar(
    repo:    RepoDep,
    http:    HttpDep,
    user_id: CurrentUserDep,
    background_tasks: BackgroundTasks,
    days:    int = Query(default=30, ge=1, le=90, description="가져올 기간 (일)"),
) -> dict:
    """Google 캘린더 이벤트를 SYNC schedules 테이블로 import.

    - 이미 존재하는 google_event_id는 스킵 (중복 방지)
    - 종일 이벤트 스킵
    - 기간 내 이벤트 전체를 페이지 순회로 가져와 1회 bulk insert
    """
    access_token = await _get_valid_token(http, repo, user_id)

    # 조회 기간 설정 (KST 현재 기준 days일)
    from datetime import timedelta
    now       = datetime.now(tz=timezone.utc)
    time_min  = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    time_max  = (now + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Google Calendar API 호출 — nextPageToken이 없어질 때까지 순회
    # (첫 페이지만 읽으면 오름차순이라 오래된 일정만 들어오고 다가오는 미팅이 잘림)
    events: list[dict] = []
    page_token: str | None = None
    try:
        while True:
            params = {
                "timeMin":      time_min,
                "timeMax":      time_max,
                "maxResults":   2500,   # 페이지당 API 상한
                "singleEvents": "true",
                "orderBy":      "startTime",
            }
            if page_token:
                params["pageToken"] = page_token
            res = await http.get(
                _GOOGLE_CAL_URL,
                headers={"Authorization": f"Bearer {access_token}"},
                params=params,
            )
            if res.status_code == 401:
                raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Google 인증이 만료되었습니다. 재연동이 필요합니다.")
            if res.status_code != 200:
                raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Google Calendar 조회 실패")

            body = res.json()
            events += body.get("items", [])
            page_token = body.get("nextPageToken")
            if not page_token:
                break
    except HTTPException:
        raise
    except Exception:
        logger.exception("Google Calendar API 호출 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Google Calendar 조회 중 오류가 발생했습니다.")

    # 이번에 받은 이벤트 id만 기존 import 여부 조회 (중복 방지)
    # 사용자 import 이력 전체를 limit 없이 읽으면 PostgREST max_rows(기본 1000)에서 잘려 중복 import됨
    # ponytail: 앱 레벨 사전 조회라 동시 동기화 경쟁은 못 막음 → (user_id, google_event_id) 유니크 인덱스 + upsert로 승격
    event_ids = [e["id"] for e in events if e.get("id")]
    existing_ids: set[str] = set()
    for i in range(0, len(event_ids), 100):  # in.(...) 필터는 URL에 실리므로 100개씩 나눠 조회
        existing_res = (
            await repo._db.table("schedules")
            .select("google_event_id")
            .eq("user_id", user_id)
            .in_("google_event_id", event_ids[i:i + 100])
            .execute()
        )
        existing_ids.update(row["google_event_id"] for row in (existing_res.data or []))

    imported = skipped_allday = skipped_duplicate = 0
    errors   = 0
    records: list[dict] = []

    for event in events:
        event_id = event.get("id")

        # 중복 스킵
        if event_id and event_id in existing_ids:
            skipped_duplicate += 1
            continue

        record = _parse_event(event, user_id)

        # 종일 이벤트 스킵
        if record is None:
            skipped_allday += 1
            continue

        records.append(record)

    # 이벤트마다 왕복하던 insert를 1회 bulk insert로. 한 문장이라 한 건만 잘못돼도 전체가 거부되므로,
    # 실패하면 기존 방식(건별 insert)으로 다시 시도해 문제 이벤트만 errors로 집계
    saved: list[dict] = []  # 저장된 행(id 포함) — 지식 그래프 투영용
    if records:
        try:
            res = await repo._db.table("schedules").insert(records).execute()
            saved = res.data or []
            imported = len(records)
        except Exception:
            logger.exception("일정 bulk import 실패 → 건별 재시도 | user_id=%s count=%d", user_id, len(records))
            for record in records:
                try:
                    saved.append(await repo.insert(record))
                    imported += 1
                except Exception:
                    logger.exception("일정 import 실패 | user_id=%s event=%s", user_id, record.get("google_event_id"))
                    errors += 1
        # 지난 날짜 일정은 야간 배치가 다시 읽지 않으므로 가져온 즉시 투영한다 (응답 후 실행, 실패는 로깅만)
        background_tasks.add_task(project_schedules, repo, user_id, saved)

    logger.info(
        "Google Calendar sync 완료 | user_id=%s imported=%d dup=%d allday=%d errors=%d",
        user_id, imported, skipped_duplicate, skipped_allday, errors,
    )

    return {
        "imported":          imported,
        "skipped_duplicate": skipped_duplicate,
        "skipped_allday":    skipped_allday,
        "errors":            errors,
    }


@router.delete("/disconnect", status_code=status.HTTP_200_OK)
async def disconnect_calendar(repo: RepoDep, user_id: CurrentUserDep) -> dict:
    """Google Calendar 연동 해제 (토큰 삭제)."""
    await repo.delete_google_tokens(user_id=user_id)
    logger.info("Google Calendar 연동 해제 | user_id=%s", user_id)
    return {"message": "연동이 해제되었습니다."}
