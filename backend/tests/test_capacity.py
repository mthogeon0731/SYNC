"""서버 용량·과부하 방어 회귀 테스트 — 처리 중 요청 상한·OpenAI 칸 분리·증류 대기열·사용자별 LTM 락·캐시·Redis 차단기 (네트워크 없음)."""
import asyncio
import copy
import gc
import logging
import os
import sys
import threading
import time
from datetime import datetime
from types import SimpleNamespace

import httpx
import jwt as pyjwt
import pytest
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient
from starlette.requests import Request

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core import auth, limits, middleware, scheduler, state
from app.core.config import get_settings
from app.core.middleware import (
    HEALTH_PATH,
    BodySizeLimitMiddleware,
    InFlightLimitMiddleware,
    RateLimitMiddleware,
    RequestDurationMiddleware,
    RequestIDMiddleware,
    _RateLimiter,
    get_request_id,
)
from app.db.repository import USER_SETTINGS_DEFAULTS, ScheduleRepository
from app.routers import cron, navigation, reports, schedules
from app.services import ai, push
from test_repository_idor import _FakeClient, _FakeResult

_SECRET = "pytest-only-fixed-secret-32-bytes-min"


@pytest.fixture
def openai_slots(monkeypatch):
    """OpenAI 칸 설정을 테스트 안에서 바꾸고 끝나면 되돌린다."""
    for name in ("_OPENAI_SEM", "_OPENAI_BG_SEM", "_QUEUE_WAIT", "_QUEUE_MAX"):
        monkeypatch.setattr(ai, name, getattr(ai, name))
    return ai.configure_openai_sem


def _fake_openai(create):
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def _answer(content: str):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


# ── 처리 중 요청 수 상한 ──────────────────────────────────────────
async def test_in_flight_limit_sheds_excess_requests_immediately():
    # 기존: 상한이 없어 과부하 때 전부 받아 줄을 세웠다 (가상 사용자 1,000명에서 p95 12초)
    gate = asyncio.Event()
    app = FastAPI()
    app.add_middleware(InFlightLimitMiddleware, limit=1)

    @app.get("/slow")
    async def slow():
        await gate.wait()
        return {"ok": True}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        first = asyncio.create_task(client.get("/slow"))
        await asyncio.sleep(0.05)  # 첫 요청이 자리를 잡을 때까지
        shed = await asyncio.wait_for(client.get("/slow"), 3)  # 상한이 듣지 않으면 멈추지 않고 여기서 실패한다
        assert shed.status_code == 503 and shed.headers["retry-after"] == "1"
        gate.set()
        assert (await first).status_code == 200
        assert (await client.get("/slow")).status_code == 200  # 자리가 돌아왔다


async def test_in_flight_slot_returns_when_response_is_sent_not_when_background_work_ends():
    # 응답 뒤에 도는 증류(BackgroundTasks)까지 세면, 증류가 밀릴 때 멀쩡한 요청을 503으로 돌려보내게 된다
    background = asyncio.Event()

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})
        await background.wait()

    async def boom(scope, receive, send):
        raise RuntimeError("응답 전에 실패")

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        pass

    scope = {"type": "http", "path": "/x", "method": "GET"}
    mw = InFlightLimitMiddleware(inner, limit=1)
    task = asyncio.create_task(mw(scope, receive, send))
    await asyncio.sleep(0.01)
    assert mw.in_flight == 0 and not task.done()
    background.set()
    await task
    assert mw.in_flight == 0  # 응답 끝과 종료에서 두 번 돌려주지 않는다

    # 여러 조각으로 나가는 응답은 마지막 조각까지 자리를 쥔다
    more = asyncio.Event()

    async def streaming(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"a", "more_body": True})
        await more.wait()
        await send({"type": "http.response.body", "body": b"b"})

    stream_mw = InFlightLimitMiddleware(streaming, limit=1)
    task = asyncio.create_task(stream_mw(scope, receive, send))
    await asyncio.sleep(0.01)
    assert stream_mw.in_flight == 1
    more.set()
    await task
    assert stream_mw.in_flight == 0

    failing = InFlightLimitMiddleware(boom, limit=1)
    with pytest.raises(RuntimeError):
        await failing(scope, receive, send)
    assert failing.in_flight == 0  # 응답을 못 보내고 끝나도 자리는 돌려준다


def test_health_path_skips_rate_limit_and_overload_shedding(monkeypatch):
    monkeypatch.setattr(middleware, "limiter", _RateLimiter())
    monkeypatch.setattr(get_settings(), "rate_limit_default", 2)
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(InFlightLimitMiddleware, limit=0)  # 항상 과부하

    @app.get(HEALTH_PATH)
    async def healthz():
        return {"status": "ok"}

    @app.get("/other")
    async def other():
        return {}

    client = TestClient(app)
    assert [client.get(HEALTH_PATH).status_code for _ in range(5)] == [200] * 5
    assert client.get("/other").status_code == 503


def test_real_app_health_route_needs_no_login():
    from app import app as real_app

    res = TestClient(real_app).get(HEALTH_PATH)
    assert res.status_code == 200 and res.json() == {"status": "ok"}


# ── 순수 ASGI 미들웨어 ────────────────────────────────────────────
def test_request_id_reaches_endpoint_state_and_background_task():
    app = FastAPI()
    app.add_middleware(RequestDurationMiddleware)
    app.add_middleware(RequestIDMiddleware)
    seen = {}

    @app.get("/x")
    async def x(request: Request, tasks: BackgroundTasks):
        seen["endpoint"] = get_request_id()
        seen["state"] = request.state.request_id
        tasks.add_task(lambda: seen.__setitem__("background", get_request_id()))
        return {}

    res = TestClient(app).get("/x", headers={"X-Request-ID": "abc-123"})
    assert res.headers["x-request-id"] == "abc-123"
    assert seen == {"endpoint": "abc-123", "state": "abc-123", "background": "abc-123"}
    assert res.headers["x-response-time"].endswith("ms")


def test_rate_limited_response_keeps_request_id_and_security_headers(monkeypatch):
    monkeypatch.setattr(middleware, "limiter", _RateLimiter())
    monkeypatch.setattr(get_settings(), "rate_limit_default", 1)
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(RequestIDMiddleware)

    @app.get("/x")
    async def x():
        return {}

    client = TestClient(app)
    assert client.get("/x").status_code == 200
    res = client.get("/x")
    assert res.status_code == 429 and res.headers["retry-after"] == "60"
    assert "x-request-id" in res.headers and res.headers["x-content-type-options"] == "nosniff"


# ── OpenAI 칸 분리·대기 상한 ──────────────────────────────────────
async def test_interactive_call_fails_fast_when_slots_are_full_and_background_lane_stays_free(openai_slots):
    # 기존: 대화형·증류가 같은 20칸을 썼고 대기에 상한이 없었다 (동시 60명에서 응답 24초)
    openai_slots(5, queue_wait=0.05)  # 대화형 4칸 + 백그라운드 1칸
    release = asyncio.Event()

    async def _create(**kwargs):
        await release.wait()
        return _answer("ok")

    slow = _fake_openai(_create)
    call = lambda: ai._create_completion(slow, reasoning_effort="", model="m", messages=[])  # noqa: E731
    holders = [asyncio.create_task(call()) for _ in range(4)]
    await asyncio.sleep(0.01)

    with pytest.raises(ai.AIBusyError):
        await asyncio.wait_for(call(), 3)
    async with asyncio.timeout(3):  # 대화형이 꽉 차 있어도 증류 칸은 비어 있다
        async with ai._background_slot():
            pass

    # 증류 호출(background=True)은 대화형 칸을 잡지 않는다 — 칸은 _distill이 백그라운드 쪽에서 잡는다
    async def _now(**kwargs):
        return _answer("bg")

    bg_call = ai._create_completion(_fake_openai(_now), reasoning_effort="", background=True, model="m", messages=[])
    assert await asyncio.wait_for(bg_call, 3) == "bg"

    release.set()
    assert await asyncio.gather(*holders) == ["ok"] * 4


async def test_interactive_queue_length_is_capped_at_twice_the_slots(openai_slots):
    # 시간 상한만 있으면 기다리는 요청이 처리 중 요청 한도를 차지해 다른 조회까지 503으로 밀어낸다
    openai_slots(5, queue_wait=30)  # 대화형 4칸 → 줄은 8건까지
    release = asyncio.Event()

    async def _create(**kwargs):
        await release.wait()
        return _answer("ok")

    slow = _fake_openai(_create)
    call = lambda: ai._create_completion(slow, reasoning_effort="", model="m", messages=[])  # noqa: E731
    running_and_queued = [asyncio.create_task(call()) for _ in range(4 + 8)]
    await asyncio.sleep(0.01)
    assert ai._fg_waiting == 8

    started = time.monotonic()
    with pytest.raises(ai.AIBusyError):
        await call()
    assert time.monotonic() - started < 1  # 30초를 기다리지 않고 바로 돌려보낸다

    release.set()
    assert await asyncio.gather(*running_and_queued) == ["ok"] * 12 and ai._fg_waiting == 0

    openai_slots(5)  # 워커처럼 대기 상한 없이 설정하면 줄 길이도 묶지 않는다
    assert ai._QUEUE_MAX is None


async def test_request_slot_is_shared_by_the_calls_inside_one_request(openai_slots):
    # 기존: 호출마다 따로 줄을 서서, 과부하 때 첫 호출만 마치고 다음 호출에서 거절되는 요청이 칸을 낭비했다
    openai_slots(5, queue_wait=0.05)  # 대화형 4칸
    free_during_call = []

    async def _create(**kwargs):
        free_during_call.append(ai._OPENAI_SEM._value)
        return _answer("ok")

    async with ai.openai_request_slot():
        assert ai._OPENAI_SEM._value == 3
        for _ in range(2):  # 파싱 → 인사이트
            assert await ai._create_completion(_fake_openai(_create), reasoning_effort="", model="m", messages=[]) == "ok"
    assert free_during_call == [3, 3]  # 요청이 쥔 칸을 이어 썼다 — 호출마다 새로 잡지 않는다
    assert ai._OPENAI_SEM._value == 4 and ai._holds_slot.get() is False


def _insight_app(monkeypatch, *, repo=None):
    """실제 앱에 인증·저장소만 바꿔 끼운 /api/insight 호출 준비 — dependency_overrides는 호출자가 비운다."""
    from app import app as real_app
    from app.core.deps import get_repo

    monkeypatch.setattr(middleware, "limiter", _RateLimiter())
    monkeypatch.setattr(limits, "limiter", _RateLimiter())
    for name in ("openai", "http", "supabase"):
        monkeypatch.setattr(state._state, name, object(), raising=False)
    real_app.dependency_overrides[auth.get_current_user] = lambda: "u1"
    real_app.dependency_overrides[get_repo] = lambda: repo or object()
    return real_app


_INSIGHT_BODY = {"title": "점심 약속", "date": "2026-11-13", "hour": 12, "duration": 1}


def test_insight_is_rejected_before_calling_openai_when_no_slot_is_free(monkeypatch, openai_slots):
    openai_slots(5, queue_wait=0.05)
    ai._OPENAI_SEM._value = 0  # 대화형 칸이 모두 쓰이는 중
    parsed = []

    async def _parse(*args, **kwargs):
        parsed.append(1)

    monkeypatch.setattr(schedules, "parse_schedule", _parse)
    real_app = _insight_app(monkeypatch)
    try:
        res = TestClient(real_app).post("/api/insight", json=_INSIGHT_BODY)
    finally:
        real_app.dependency_overrides.clear()
    assert res.status_code == 503 and res.headers["retry-after"] == "5" and parsed == []
    # 자리가 없어 돌아간 요청은 사용자 한도를 쓰지 않는다 — 과부하가 길어져도 성공한 적 없는 사용자의 일일 한도가 줄지 않는다
    assert not [key for key in limits.limiter._windows if key[0] == "user:u1"]


def test_insight_survives_a_geocoding_failure_and_leaves_no_call_running_without_a_slot(monkeypatch, openai_slots):
    # 지오코딩 예외가 먼저 나가면 요청은 500으로 끝나고, 남은 인사이트 호출이 칸 없이 OpenAI를 불렀다(재현으로 확인)
    from app.models.schemas import ParsedScheduleData

    openai_slots(5, queue_wait=0.05)
    saved = []

    async def _parse(openai, title):
        return ParsedScheduleData(title=title, location="강남역")

    async def _insight(**kwargs):
        await asyncio.sleep(0.05)  # 지오코딩이 먼저 실패한다
        return "메모"

    async def _boom(*args, **kwargs):
        raise RuntimeError("geocoder bug")

    async def _distill(**kwargs):
        pass

    class _Repo:
        async def insert(self, record):
            saved.append(record)
            return {"id": "s1", **record}

    monkeypatch.setattr(schedules, "parse_schedule", _parse)
    monkeypatch.setattr(schedules, "generate_insight_text", _insight)
    monkeypatch.setattr(schedules, "distill_and_update_ltm", _distill)
    for name in ("geocode_with_kakao", "geocode_with_naver", "geocode_with_nominatim"):
        monkeypatch.setattr(schedules, name, _boom)
    monkeypatch.setattr(get_settings(), "kakao_rest_api_key", "k")
    real_app = _insight_app(monkeypatch, repo=_Repo())
    try:
        res = TestClient(real_app).post("/api/insight", json=_INSIGHT_BODY)
    finally:
        real_app.dependency_overrides.clear()
    assert res.status_code == 201 and res.json()["insight"] == "메모"
    assert saved[0]["dest_lat"] is None and saved[0]["location"] == "강남역"  # 좌표 없이 저장된다
    assert ai._OPENAI_SEM._value == 4


def test_insight_without_login_is_401_and_never_waits_for_a_slot(monkeypatch, openai_slots):
    # 인증이 칸보다 먼저다 — 로그인하지 않은 요청이 OpenAI 대기 줄을 채워 정상 사용자를 밀어내지 못한다
    openai_slots(5, queue_wait=30)
    ai._OPENAI_SEM._value = 0
    real_app = _insight_app(monkeypatch)
    real_app.dependency_overrides.pop(auth.get_current_user)
    started = time.monotonic()
    try:
        res = TestClient(real_app).post("/api/insight", json=_INSIGHT_BODY)
    finally:
        real_app.dependency_overrides.clear()
    assert res.status_code == 401 and time.monotonic() - started < 5 and ai._fg_waiting == 0


def test_insight_returns_its_slot_before_the_background_distill_runs(monkeypatch, openai_slots):
    # 기본 scope의 yield 의존성은 응답 뒤 BackgroundTasks가 끝날 때까지 살아 있다 — 칸을 증류 내내 쥐면 안 된다
    from app.models.schemas import ParsedScheduleData

    openai_slots(5, queue_wait=0.05)
    free = {}

    async def _parse(openai, title):
        free["during_request"] = ai._OPENAI_SEM._value
        return ParsedScheduleData(title=title)

    async def _insight(**kwargs):
        return "메모"

    async def _distill(**kwargs):
        free["during_distill"] = ai._OPENAI_SEM._value

    class _Repo:
        async def insert(self, record):
            return {"id": "s1", **record}

    monkeypatch.setattr(schedules, "parse_schedule", _parse)
    monkeypatch.setattr(schedules, "generate_insight_text", _insight)
    monkeypatch.setattr(schedules, "distill_and_update_ltm", _distill)
    real_app = _insight_app(monkeypatch, repo=_Repo())
    try:
        res = TestClient(real_app).post("/api/insight", json=_INSIGHT_BODY)
    finally:
        real_app.dependency_overrides.clear()
    assert res.status_code == 201
    assert free == {"during_request": 3, "during_distill": 4}


def test_report_route_turns_busy_openai_into_503_and_keeps_its_user_budget(monkeypatch):
    # 리포트는 OpenAI를 한 번 부르는 경로 — 자리가 없으면 500이 아니라 503 + Retry-After, 사용자 한도(분당 3회)는 그대로 듣는다
    async def _busy(*args, **kwargs):
        raise ai.AIBusyError("busy")

    class _Repo:
        async def get_rated_records_between(self, **kwargs):
            return [{"date": "2026-11-02", "rating": 4.0, "hour": 10.0, "title": "t", "category": "업무"}] * 3

    monkeypatch.setattr(reports, "_create_completion", _busy)
    real_app = _insight_app(monkeypatch, repo=_Repo())
    try:
        client = TestClient(real_app)
        codes = [client.post("/api/reports/happiness/week?start=2026-11-02") for _ in range(4)]
    finally:
        real_app.dependency_overrides.clear()
    assert [res.status_code for res in codes] == [503, 503, 503, 429]
    assert codes[0].headers["retry-after"] == "5"


# ── 증류 대기열 ───────────────────────────────────────────────────
class _MemoryRepo:
    def __init__(self):
        self.calls = []

    async def get_user_ltm(self, **kwargs):
        self.calls.append("ltm")
        return {}

    async def get_user_glossary(self, **kwargs):
        return []

    async def upsert_user_ltm(self, **kwargs):
        self.calls.append("upsert")

    async def upsert_glossary_terms(self, **kwargs):
        pass


async def test_distill_is_skipped_when_backlog_is_full_but_graph_projection_still_runs(monkeypatch):
    projected, called = [], []

    async def _project(repo, user_id, rows):
        projected.append(rows)

    async def _completion(*args, **kwargs):
        called.append(1)
        return "{}"

    monkeypatch.setattr(ai, "project_schedules", _project)
    monkeypatch.setattr(ai, "_create_completion", _completion)
    monkeypatch.setattr(ai, "_bg_waiting", ai._BG_BACKLOG_MAX)
    repo = _MemoryRepo()
    await ai.distill_and_update_ltm(None, repo, "u1", {"id": "s1", "title": "회의", "date": "2026-11-13"})
    assert len(projected) == 1 and called == [] and repo.calls == []


async def test_distill_reads_memory_only_after_it_gets_a_background_slot(monkeypatch, openai_slots):
    # 대기열에서 기다린 만큼 오래된 기억이 프롬프트에 실리지 않게 — 칸을 잡은 뒤에 읽는다
    openai_slots(5)  # 백그라운드 1칸

    async def _completion(*args, **kwargs):
        assert kwargs["background"] is True
        return '{"new_insights": [], "pattern_updates": {}, "people_updates": [], "new_glossary_terms": []}'

    monkeypatch.setattr(ai, "_create_completion", _completion)
    repo = _MemoryRepo()
    async with ai._background_slot():
        task = asyncio.create_task(ai._distill(openai=None, repo=repo, user_id="u1", log_text="x", met={}, tag="t"))
        await asyncio.sleep(0.01)
        assert repo.calls == [] and ai._bg_waiting == 1
    await task
    assert repo.calls == ["ltm", "ltm", "upsert"] and ai._bg_waiting == 0


async def test_ltm_write_lock_is_per_user_and_does_not_accumulate():
    # 기존: 락 하나가 모든 사용자의 기억 저장을 한 줄로 세웠다
    mine = ai._ltm_write_lock("a")
    assert ai._ltm_write_lock("a") is mine
    async with mine:
        assert not ai._ltm_write_lock("b").locked()
    del mine
    gc.collect()
    assert len(ai._LTM_WRITE_LOCKS) == 0


# ── 캐시 ──────────────────────────────────────────────────────────
async def test_verified_token_is_cached_until_it_expires(monkeypatch):
    monkeypatch.setattr(get_settings(), "supabase_jwt_secret", _SECRET)
    monkeypatch.setattr(get_settings(), "dev_mode", False)
    calls = []
    real_decode = auth._decode_jwt

    def _counting(token):
        calls.append(1)
        return real_decode(token)

    monkeypatch.setattr(auth, "_decode_jwt", _counting)
    token = pyjwt.encode(
        {"sub": "user-1", "aud": "authenticated", "exp": int(time.time()) + 600}, _SECRET, algorithm="HS256",
    )
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)

    def _request():
        return Request({"type": "http", "headers": [], "state": {}})

    assert await auth.get_current_user(_request(), creds) == "user-1"
    cached_request = _request()
    assert await auth.get_current_user(cached_request, creds) == "user-1"
    assert len(calls) == 1 and cached_request.state.user_id == "user-1"  # 두 번째는 서명을 다시 확인하지 않는다

    # 기억해 둔 만료 시각이 지났으면 캐시를 쓰지 않고 전체 검증으로 간다
    (key,) = auth._VERIFIED.keys()
    auth._VERIFIED[key] = ("user-1", time.time() - 1)
    assert await auth.get_current_user(_request(), creds) == "user-1" and len(calls) == 2

    # 검증에 실패한 토큰은 기억하지 않는다
    forged = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token[:-4] + "AAAA")
    with pytest.raises(HTTPException):
        await auth.get_current_user(_request(), forged)
    assert len(auth._VERIFIED) == 1
    assert token.encode() not in auth._VERIFIED and token not in auth._VERIFIED  # 토큰 원문은 두지 않는다


async def test_suggestions_are_cached_per_user_and_input_and_busy_openai_returns_empty(monkeypatch):
    # 기존: Calendar를 오늘로 열 때마다 OpenAI를 다시 불렀다
    rl = _RateLimiter()
    monkeypatch.setattr(limits, "limiter", rl)
    calls = []

    async def _generate(**kwargs):
        calls.append(kwargs["user_id"])
        return [{
            "original_id": "s1", "title": "보고서", "category": "업무",
            "suggested_hour": 10.0, "duration": 1.0, "reason": "오전에 두었습니다",
        }]

    monkeypatch.setattr(schedules, "generate_schedule_suggestions", _generate)
    today = [{"title": "점심", "hour": 12.0, "duration": 1.0}]

    class _Repo:
        async def get_unrated_schedules_for_date(self, **kwargs):
            return [{"id": "s1", "title": "보고서", "category": "업무"}]

        async def list_by_date(self, **kwargs):
            return list(today)

    ask = lambda user: schedules.get_schedule_suggestions(_Repo(), None, user, date="2026-11-13")  # noqa: E731
    assert await ask("u1") == await ask("u1") and calls == ["u1"]
    spent = sum(len(dq) for key, dq in rl._windows.items() if key[:2] == ("user:u1", "suggest"))
    assert spent == 1  # 캐시에서 준 응답은 사용자 한도를 쓰지 않는다
    today.append({"title": "회의", "hour": 15.0, "duration": 1.0})  # 오늘 일정이 바뀌면 다시 계산한다
    await ask("u1")
    await ask("u2")  # 다른 사용자와 결과를 나눠 쓰지 않는다
    assert calls == ["u1", "u1", "u2"]

    async def _busy(**kwargs):
        raise ai.AIBusyError("busy")

    monkeypatch.setattr(schedules, "generate_schedule_suggestions", _busy)
    assert await ask("u3") == []  # 자리가 없으면 오류 대신 빈 목록
    assert all(key[0] != "u3" for key in schedules._SUGGEST_CACHE)


async def test_transport_history_is_read_once_until_the_user_logs_a_new_choice():
    reads = []

    class _Repo:
        async def get_transport_history(self, **kwargs):
            reads.append(1)
            return ["walk"]

        async def log_transport_choice(self, **kwargs):
            pass

    repo = _Repo()
    assert await navigation._transport_history(repo, "u1") == ["walk"]
    await navigation._transport_history(repo, "u1")
    assert len(reads) == 1
    await navigation.log_transport_choice(navigation.TransportLogRequest(mode="walk"), repo, "u1")
    await navigation._transport_history(repo, "u1")
    assert len(reads) == 2


# ── 한도 저장소(Redis) ────────────────────────────────────────────
async def test_redis_outage_is_skipped_for_a_while_then_retried():
    # 차단기가 없으면 Redis 장애 동안 모든 요청이 타임아웃만큼씩 느려진다
    rl = _RateLimiter()
    rl._redis = object()
    calls = []

    async def _script(**kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionError("down")
        return 1

    rl._script = _script
    assert await rl.is_allowed("ip", "bucket", 5, 60) and len(calls) == 1  # 실패 → 인메모리로 셈
    assert await rl.is_allowed("ip", "bucket", 5, 60) and len(calls) == 1  # 한동안 Redis를 부르지 않음
    rl._redis_down_until = 0.0
    assert await rl.is_allowed("ip", "bucket", 5, 60) and len(calls) == 2  # 시간이 지나면 다시 Redis로


async def test_redis_retry_after_outage_is_probed_by_one_request_only():
    # 다시 시도할 때 모든 요청이 한꺼번에 Redis를 기다리면, 아직 죽어 있을 때 그 순간의 요청이 전부 타임아웃만큼 멈춘다
    rl = _RateLimiter()
    rl._redis = object()
    rl._redis_down_until = time.monotonic() - 1  # 차단 시간이 막 지났다
    answer = asyncio.Event()
    calls = []

    async def _script(**kwargs):
        calls.append(1)
        await answer.wait()
        return 1

    rl._script = _script
    probe = asyncio.create_task(rl.is_allowed("ip", "bucket", 5, 60))
    await asyncio.sleep(0.01)
    others = await asyncio.wait_for(asyncio.gather(*(rl.is_allowed("ip", "bucket", 5, 60) for _ in range(3))), 3)
    assert others == [True, True, True] and len(calls) == 1  # 나머지는 기다리지 않고 인메모리로 센다
    answer.set()
    assert await probe is True and rl._redis_down_until == 0.0  # 응답이 오면 복귀
    await rl.is_allowed("ip", "bucket", 5, 60)
    assert len(calls) == 2


async def test_redis_startup_failure_keeps_client_for_later_recovery(monkeypatch):
    # 기존: 기동 순간 연결에 한 번 실패하면 그 프로세스는 끝까지 인메모리 모드였다
    import redis.asyncio

    captured = {}

    class _Fake:
        def register_script(self, lua):
            return "script"

        async def ping(self):
            raise ConnectionError("not yet")

        async def aclose(self):
            pass

    def _from_url(url, **kwargs):
        captured.update(kwargs)
        return _Fake()

    monkeypatch.setattr(redis.asyncio.Redis, "from_url", staticmethod(_from_url))
    rl = _RateLimiter()
    await rl.startup("redis://example:6379")
    try:
        assert rl._redis is not None and rl._script == "script"
        assert rl._redis_down_until > time.monotonic()
        assert captured["socket_timeout"] == captured["socket_connect_timeout"] == middleware._REDIS_TIMEOUT_SEC
    finally:
        await rl.shutdown()


# ── 외부 호출 격리 ────────────────────────────────────────────────
async def test_push_runs_on_its_own_thread_pool(monkeypatch):
    # 기본 스레드풀은 JWT 검증도 쓴다 — 푸시 서버가 느려져도 인증이 밀리지 않게 풀을 따로 둔다
    names = []
    monkeypatch.setattr(push, "webpush", lambda **kwargs: names.append(threading.current_thread().name))
    monkeypatch.setattr(push, "_to_der_b64", lambda key: "der")
    monkeypatch.setattr(get_settings(), "vapid_private_key", "k")
    assert await push.send_push(endpoint="https://fcm.googleapis.com/x", p256dh="p", auth="a", title="t", body="b")
    assert names and names[0].startswith("webpush")


async def test_supabase_client_is_created_with_a_call_timeout(monkeypatch):
    # 기존: 라이브러리 기본값 120초 — DB가 느려지면 모든 요청이 2분씩 매달렸다
    seen = {}

    async def _create(url, key, options=None):
        seen["options"] = options
        return "client"

    monkeypatch.setattr(state, "acreate_client", _create)
    assert await state.create_supabase("https://example.supabase.co", "k") == "client"
    assert seen["options"].postgrest_client_timeout is state.SUPABASE_TIMEOUT
    assert state.SUPABASE_TIMEOUT.read <= 15


# ── 워커 ──────────────────────────────────────────────────────────
async def test_nudge_candidates_are_read_to_the_end_page_by_page():
    # 기존: 500행에서 잘라, 사용자가 늘면 시작이 늦은 일정(= 지금 넛지를 보낼 일정)부터 조용히 빠졌다
    rows = [{"id": f"s{i}", "hour": 10 + i / 100} for i in range(5)]
    # 둘째 쪽은 조회 도중 행이 끼어들어 한 칸 밀린 상황(s1이 다시 나옴)
    fake = _FakeClient([_FakeResult(rows[0:2]), _FakeResult(rows[1:3]), _FakeResult(rows[3:5]), _FakeResult([])])
    got = await ScheduleRepository(fake).get_upcoming_schedules_for_nudge(
        date="2026-11-13", hour_gte=10, hour_lt=11, page=2,
    )
    assert [r["id"] for r in got] == ["s0", "s1", "s2", "s3", "s4"]
    assert [args for name, args, _ in fake.call_log if name == "range"] == [(0, 1), (2, 3), (4, 5), (6, 7)]
    # 쪽을 나눠 읽으려면 순서가 고정돼야 한다 — 시각이 같은 일정은 id로 가른다
    assert [args for name, args, _ in fake.call_log if name == "order"][:2] == [("hour",), ("id",)]


async def test_user_settings_are_fetched_in_chunks_so_the_url_stays_short():
    ids = [f"u{i:03d}" for i in range(250)]
    fake = _FakeClient([
        _FakeResult([{"user_id": "u000", "briefing_lead_min": 30, "recovery_auto": False}]),
        _FakeResult([]),
        _FakeResult([]),
    ])
    settings = await ScheduleRepository(fake).get_settings_for_users(user_ids=ids)
    assert [len(args[1]) for name, args, _ in fake.call_log if name == "in_"] == [100, 100, 50]
    assert len(settings) == 250
    assert settings["u000"] == {"briefing_lead_min": 30, "recovery_auto": False}
    assert settings["u249"] == USER_SETTINGS_DEFAULTS


async def test_nightly_distill_runs_users_in_parallel_and_isolates_failures(monkeypatch):
    # 기존: 한 명씩 차례로 — 소요 시간이 사용자 수 × OpenAI 응답 시간이었다
    running = peak = 0
    done = []

    async def _distill(*, openai, repo, user_id, date, schedules, deltas):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1
        if user_id == "bad":
            raise RuntimeError("openai down")
        done.append(user_id)

    class _Repo:
        async def get_active_users_for_date(self, *, date):
            assert date == "2026-11-12"
            return ["u1", "u2", "bad", "empty", "u3"]

        async def list_by_date(self, *, user_id, date):
            return [] if user_id == "empty" else [{"id": "s"}]

        async def get_reflection_deltas_for_date(self, *, user_id, date):
            return []

    monkeypatch.setattr(scheduler, "distill_daily_batch", _distill)
    monkeypatch.setattr(scheduler, "_kst_now", lambda: datetime(2026, 11, 13, 2, 0, tzinfo=scheduler._KST))
    result = await scheduler.run_nightly_distill(_Repo(), openai=None)
    assert result == {"date": "2026-11-12", "total_users": 5, "success": 3, "failed": 1, "skipped": 1}
    assert sorted(done) == ["u1", "u2", "u3"] and peak > 1


async def test_pending_pushes_go_out_right_away_when_the_worker_shuts_down(monkeypatch):
    # 기존: SIGTERM 처리가 없어, 재배포 때 보낼 시각을 기다리던 푸시가 그대로 사라졌다
    monkeypatch.setattr(scheduler, "_flushing", False)
    started = time.monotonic()
    await scheduler._sleep_until_due(0.05)
    assert 0.04 <= time.monotonic() - started < 0.5  # 평소에는 정한 시각까지 기다린다

    sent = []

    async def _waiting_push():
        await scheduler._sleep_until_due(300)  # 5분 뒤에 보낼 푸시
        sent.append("push")

    task = asyncio.create_task(_waiting_push())
    scheduler._bg_tasks.add(task)
    task.add_done_callback(scheduler._bg_tasks.discard)
    await asyncio.sleep(0.01)
    assert sent == []
    await scheduler.flush_pending_pushes(timeout=5)
    assert sent == ["push"]


# ── 본문을 다 받은 요청만 처리 중으로 센다 ────────────────────────
def _http_scope(method="GET", path="/x", headers=()):
    return {"type": "http", "method": method, "path": path, "headers": list(headers)}


def _body_receive(*chunks):
    """본문 조각을 차례로 주고, 그 뒤로는 끊길 때까지 기다리는 receive."""
    pending = list(chunks)

    async def receive():
        if pending:
            chunk = pending.pop(0)
            return {"type": "http.request", "body": chunk, "more_body": bool(pending)}
        await asyncio.Event().wait()

    return receive


async def _ok_app(scope, receive, send):
    message = await receive()
    body = message["body"] if not message.get("more_body") else b"(not whole)"
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": body})


async def test_stalled_body_does_not_hold_an_in_flight_slot_and_gets_408():
    # 실측: 본문을 보내지 않는 POST 200개가 처리 중 요청 자리를 전부 쥐어, 정상 요청이 모두 503이 됐다
    limiter_mw = InFlightLimitMiddleware(_ok_app, limit=1)
    chain = BodySizeLimitMiddleware(limiter_mw, max_bytes=100, receive_timeout=0.2)

    stalled_out, ok_out = [], []

    async def never():
        await asyncio.Event().wait()

    async def collect(out, message):
        out.append(message)

    stalled = asyncio.create_task(chain(
        _http_scope("POST", headers=[(b"content-length", b"10")]), never, lambda m: collect(stalled_out, m),
    ))
    await asyncio.sleep(0.02)
    assert limiter_mw.in_flight == 0  # 본문을 기다리는 요청은 자리를 쥐지 않는다
    await asyncio.wait_for(chain(_http_scope(), _body_receive(b""), lambda m: collect(ok_out, m)), 3)
    assert ok_out[0]["status"] == 200  # 그 사이 정상 요청은 그대로 처리된다

    await asyncio.wait_for(stalled, 3)
    assert stalled_out[0]["status"] == 408
    assert (b"connection", b"close") in stalled_out[0]["headers"]  # 읽다 만 연결은 닫는다


async def test_body_is_handed_to_the_app_whole_and_chunked_overflow_is_413():
    chain = BodySizeLimitMiddleware(_ok_app, max_bytes=10, receive_timeout=1)
    out = []

    async def send(message):
        out.append(message)

    chunked = [(b"transfer-encoding", b"chunked")]
    await chain(_http_scope("POST", headers=chunked), _body_receive(b"abc", b"def"), send)
    assert out[0]["status"] == 200 and out[1]["body"] == b"abcdef"  # 나눠 온 본문을 다 받아 한 번에 넘긴다

    out.clear()
    await chain(_http_scope("POST", headers=chunked), _body_receive(b"x" * 6, b"x" * 6), send)
    assert out[0]["status"] == 413

    # 본문 없는 요청(조회 대부분)은 받을 것이 없으니 receive를 그대로 넘긴다
    seen = []

    async def inner(scope, receive, send):
        seen.append(receive)

    plain_receive = _body_receive(b"")
    await BodySizeLimitMiddleware(inner)(_http_scope(), plain_receive, send)
    assert seen == [plain_receive]


def test_shed_requests_are_not_logged_one_by_one(monkeypatch, caplog):
    # 과부하 때 거절마다 로그를 남기면 로그가 부하를 더한다 — 묶어서 한 줄만 남긴다
    monkeypatch.setattr(get_settings(), "log_all_requests", False)
    app = FastAPI()
    app.add_middleware(InFlightLimitMiddleware, limit=0)
    app.add_middleware(RequestDurationMiddleware)
    app.add_middleware(RequestIDMiddleware)

    client = TestClient(app)
    with caplog.at_level(logging.INFO, logger="app.core.middleware"):
        shed = [client.get("/x") for _ in range(3)]
    assert [res.status_code for res in shed] == [503] * 3
    assert shed[0].headers["x-content-type-options"] == "nosniff"  # 안쪽에서 나가므로 보안 헤더가 붙는다
    lines = [r.getMessage() for r in caplog.records]
    assert not any(line.startswith("REQUEST |") for line in lines)
    assert sum("과부하" in line for line in lines) == 1


def test_lifespan_passes_through_every_middleware():
    # 미들웨어가 http가 아닌 scope(lifespan)를 건드리면 기동이 실패한다 — 순수 ASGI로 바꾸면서 생긴 책임
    started = []

    @asynccontextmanager
    async def lifespan(app):
        started.append(1)
        yield

    app = FastAPI(lifespan=lifespan)
    for mw in (InFlightLimitMiddleware, BodySizeLimitMiddleware, RateLimitMiddleware,
               RequestDurationMiddleware, RequestIDMiddleware):
        app.add_middleware(mw)

    @app.get("/x")
    async def x():
        return {}

    with TestClient(app) as client:
        assert client.get("/x").status_code == 200
    assert started == [1]


def test_real_app_middleware_order():
    # 순서가 곧 보안·과부하 방어의 일부다: CORS가 가장 바깥, IP 한도가 본문 수신보다 먼저, 처리 중 요청 수 상한이 가장 안쪽
    from app import app as real_app

    assert [m.cls.__name__ for m in real_app.user_middleware] == [
        "CORSMiddleware", "RequestIDMiddleware", "RequestDurationMiddleware",
        "RateLimitMiddleware", "BodySizeLimitMiddleware", "InFlightLimitMiddleware",
    ]


async def test_lifespan_wires_supabase_timeout_and_openai_queue_limits(monkeypatch, openai_slots):
    created = {}

    async def _create(url, key, options=None):
        created["options"] = options
        return object()

    monkeypatch.setattr(state, "acreate_client", _create)
    monkeypatch.setattr(state, "_state", state.AppState())
    monkeypatch.setattr(middleware, "limiter", _RateLimiter())
    monkeypatch.setattr(get_settings(), "redis_url", "")
    async with state.lifespan(None):
        assert created["options"].postgrest_client_timeout is state.SUPABASE_TIMEOUT
        assert ai._QUEUE_WAIT == get_settings().openai_queue_wait_sec
        assert ai._QUEUE_MAX == 2 * ai._OPENAI_SEM._value > 0


# ── 증류·넛지·야간 배치의 배선 ────────────────────────────────────
async def test_concurrent_distills_for_one_user_do_not_lose_updates(monkeypatch, openai_slots):
    # 같은 사용자의 '기억 읽기 → 병합 → 저장'이 겹치면 한쪽 결과가 덮어써진다 — 사용자별 락이 막는다
    openai_slots(10)  # 백그라운드 2칸 — 두 증류가 동시에 저장 단계에 들어온다
    saved = {"insights": [], "patterns": {}, "people": {}}

    class _Repo:
        async def get_user_ltm(self, **kwargs):
            snapshot = copy.deepcopy(saved)
            await asyncio.sleep(0.01)  # 읽고 쓰는 사이에 다른 증류가 끼어들 틈
            return snapshot

        async def get_user_glossary(self, **kwargs):
            return []

        async def upsert_user_ltm(self, *, user_id, memory_json):
            saved.clear()
            saved.update(copy.deepcopy(memory_json))

        async def upsert_glossary_terms(self, **kwargs):
            pass

    answers = iter(['{"new_insights": [{"cat": "a"}]}', '{"new_insights": [{"cat": "b"}]}'])

    async def _completion(*args, **kwargs):
        return next(answers)

    monkeypatch.setattr(ai, "_create_completion", _completion)
    await asyncio.gather(*(
        ai._distill(openai=None, repo=_Repo(), user_id="u1", log_text="x", met={}, tag="t") for _ in range(2)
    ))
    assert sorted(i["cat"] for i in saved["insights"]) == ["a", "b"]


async def test_meeting_prep_push_waiting_for_its_time_goes_out_on_shutdown(monkeypatch):
    from test_user_settings import _NudgeRepo, _m

    pushes = []

    async def _generate(**kwargs):
        return "브리핑"

    async def _push(*, repo, user_id, title, body):
        pushes.append(user_id)
        return 1

    repo = _NudgeRepo([_m("a", "u15", 10, 17)])  # 10:00 기준 17분 남음 — 15분 전 사용자라 푸시는 2분 뒤
    monkeypatch.setattr(scheduler, "ScheduleRepository", lambda _client: repo)
    monkeypatch.setattr(scheduler, "generate_meeting_prep_nudge", _generate)
    monkeypatch.setattr(scheduler, "send_push_to_user", _push)
    monkeypatch.setattr(scheduler, "_nudged_ids", set())
    monkeypatch.setattr(scheduler, "_flushing", False)
    monkeypatch.setattr(scheduler, "_kst_now", lambda: datetime(2026, 11, 8, 10, 0, tzinfo=scheduler._KST))

    await scheduler.run_nudge_check_job(supabase=None, openai=None, http=None)
    await asyncio.sleep(0.05)
    assert len(repo.nudges) == 1 and pushes == []  # 넛지는 만들었고 푸시는 보낼 시각을 기다린다
    await scheduler.flush_pending_pushes(timeout=5)
    assert pushes == ["u15"]


def test_cron_route_checks_the_secret_and_returns_the_batch_result(monkeypatch):
    from app import app as real_app
    from app.core.deps import get_repo

    seen = {}

    async def _nightly(repo, openai):
        seen["args"] = (repo, openai)
        return {"date": "2026-11-12", "total_users": 2, "success": 2, "failed": 0, "skipped": 0}

    repo, openai = object(), object()
    monkeypatch.setattr(cron, "run_nightly_distill", _nightly)
    monkeypatch.setattr(get_settings(), "cron_secret", "s3cret-for-test")
    monkeypatch.setattr(middleware, "limiter", _RateLimiter())
    monkeypatch.setattr(state._state, "openai", openai, raising=False)
    real_app.dependency_overrides[get_repo] = lambda: repo
    try:
        client = TestClient(real_app)
        assert client.post("/api/cron/distill-ltm").status_code == 401
        assert client.post("/api/cron/distill-ltm", headers={"X-Cron-Secret": "wrong"}).status_code == 401
        assert seen == {}
        res = client.post("/api/cron/distill-ltm", headers={"X-Cron-Secret": "s3cret-for-test"})
    finally:
        real_app.dependency_overrides.clear()
    assert res.status_code == 200 and res.json()["success"] == 2
    assert seen["args"] == (repo, openai)
