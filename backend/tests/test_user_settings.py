"""사용자 알림 설정 — 저장소 기본값·병합, API 검증, 스케줄러 판정 테스트 (네트워크·AI 호출 없음)."""
import asyncio
import os
import sys
from datetime import datetime

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core import scheduler
from app.db.repository import USER_SETTINGS_DEFAULTS, ScheduleRepository
from app.routers import users
from test_repository_idor import _FakeClient, _FakeResult


def _calls(fake, name):
    return [(args, kwargs) for n, args, kwargs in fake.call_log if n == name]


# ── 저장소 ───────────────────────────────────────────────────────
async def test_get_user_settings_defaults_when_no_row():
    fake = _FakeClient([_FakeResult([])])
    s = await ScheduleRepository(fake).get_user_settings(user_id="u1")
    assert s == {"briefing_lead_min": 15, "recovery_auto": True}
    assert (("user_id", "u1"), {}) in _calls(fake, "eq")


async def test_get_user_settings_returns_row():
    fake = _FakeClient([_FakeResult([{"briefing_lead_min": 30, "recovery_auto": False}])])
    s = await ScheduleRepository(fake).get_user_settings(user_id="u1")
    assert s == {"briefing_lead_min": 30, "recovery_auto": False}


async def test_upsert_user_settings_payload_and_result():
    fake = _FakeClient([_FakeResult([{"user_id": "u1", "briefing_lead_min": 10, "recovery_auto": True, "updated_at": "x"}])])
    s = await ScheduleRepository(fake).upsert_user_settings(user_id="u1", data={"briefing_lead_min": 10, "recovery_auto": True})
    (payload,), kwargs = _calls(fake, "upsert")[0]
    assert payload["user_id"] == "u1" and payload["briefing_lead_min"] == 10 and payload["recovery_auto"] is True
    assert "updated_at" in payload and kwargs == {"on_conflict": "user_id"}
    assert s == {"briefing_lead_min": 10, "recovery_auto": True}


async def test_get_settings_for_users_fills_defaults():
    fake = _FakeClient([_FakeResult([{"user_id": "u2", "briefing_lead_min": 30, "recovery_auto": False}])])
    s = await ScheduleRepository(fake).get_settings_for_users(user_ids=["u2", "u1", "u2"])
    assert s == {"u1": USER_SETTINGS_DEFAULTS, "u2": {"briefing_lead_min": 30, "recovery_auto": False}}
    assert _calls(fake, "in_")[0][0] == ("user_id", ["u1", "u2"])  # 중복 제거
    assert _calls(fake, "limit")[0][0] == (2,)


async def test_get_settings_for_users_empty_skips_query():
    fake = _FakeClient([])
    assert await ScheduleRepository(fake).get_settings_for_users(user_ids=[]) == {}
    assert fake.call_log == []


# ── API ──────────────────────────────────────────────────────────
class _SettingsRepo:
    def __init__(self, current=None, fail=False):
        self.current = {**USER_SETTINGS_DEFAULTS, **(current or {})}
        self.fail, self.saved = fail, []

    async def get_user_settings(self, *, user_id):
        if self.fail:
            raise RuntimeError("db down")
        return dict(self.current)

    async def upsert_user_settings(self, *, user_id, data):
        self.saved.append((user_id, data))
        return dict(data)


async def test_get_settings_defaults():
    res = await users.get_settings(repo=_SettingsRepo(), user_id="u1")
    assert res.model_dump() == {"briefing_lead_min": 15, "recovery_auto": True}


async def test_get_settings_db_error_is_500():
    with pytest.raises(HTTPException) as exc:
        await users.get_settings(repo=_SettingsRepo(fail=True), user_id="u1")
    assert exc.value.status_code == 500


async def test_patch_merges_with_current():
    repo = _SettingsRepo(current={"briefing_lead_min": 30})
    res = await users.update_settings(body=users.UserSettingsPatch(recovery_auto=False), repo=repo, user_id="u1")
    assert repo.saved == [("u1", {"briefing_lead_min": 30, "recovery_auto": False})]
    assert res.model_dump() == {"briefing_lead_min": 30, "recovery_auto": False}


@pytest.mark.parametrize("body", [{}, {"briefing_lead_min": 20}, {"briefing_lead_min": 0}, {"recovery_auto": None}])
def test_patch_rejects_empty_or_unknown_values(body):
    with pytest.raises(ValidationError):
        users.UserSettingsPatch(**body)


@pytest.mark.parametrize("lead", [10, 15, 30])
def test_patch_accepts_allowed_leads(lead):
    assert users.UserSettingsPatch(briefing_lead_min=lead).briefing_lead_min == lead


# ── 스케줄러: 사용자별 브리핑 시점 ───────────────────────────────
def _m(sid, uid, hh, mm, category="업무"):
    # 미팅 준비 대상은 함께하는 사람이 있어야 한다(_is_productive_activity)
    return {"id": sid, "user_id": uid, "title": f"{sid} 미팅", "date": "2026-11-08", "with_who": "정하윤 심사역",
            "hour": hh + mm / 60, "duration": 1.0, "category": category}


@pytest.mark.parametrize("lead, minute, due", [
    (10, 10, True), (10, 14, True), (10, 15, False), (10, 9, False),  # 10분 전 — [10, 15)분 남은 미팅
    (30, 30, True), (30, 34, True), (30, 35, False), (30, 20, False),  # 30분 전 — [30, 35)
    (None, 15, True), (None, 19, True), (None, 20, False), (None, 10, False),  # 설정 없음 → 기본 15분
])
def test_prep_due_window_per_user(lead, minute, due):
    s = _m("m", "u", 10, minute)
    leads = {} if lead is None else {"u": lead}
    assert scheduler.prep_due([s], leads, now_float=10.0) == ([(s, lead or 15)] if due else [])


def test_prep_due_rounds_minutes():
    # 09:55에 10:10 미팅 — 부동소수로 14.9999…분이 돼도 정확히 15분으로 본다
    s = _m("m", "u", 10, 10)
    assert scheduler.prep_due([s], {}, now_float=9 + 55 / 60) == [(s, 15)]


class _NudgeRepo:
    def __init__(self, day, leads=None, fail=False):
        self.day, self.leads, self.fail, self.nudges = day, leads or {}, fail, []

    async def get_upcoming_schedules_for_nudge(self, *, date, hour_gte, hour_lt, limit=500):
        return [r for r in self.day if hour_gte <= r["hour"] < hour_lt]

    async def get_settings_for_users(self, *, user_ids):
        if self.fail:
            raise RuntimeError("db down")
        return {u: {**USER_SETTINGS_DEFAULTS, **({"briefing_lead_min": self.leads[u]} if u in self.leads else {})} for u in user_ids}

    async def insert_nudge(self, **kwargs):
        self.nudges.append(kwargs)


async def _run_nudge_job(monkeypatch, repo):
    generated, pushes = [], []

    async def _fake_generate(*, openai, http, repo, user_id, schedule, lead_min=15):
        generated.append((schedule["id"], lead_min))
        return "브리핑"

    async def _fake_push(*, repo, user_id, title, body):
        pushes.append((user_id, title))
        return 1

    monkeypatch.setattr(scheduler, "ScheduleRepository", lambda _client: repo)
    monkeypatch.setattr(scheduler, "generate_meeting_prep_nudge", _fake_generate)
    monkeypatch.setattr(scheduler, "send_push_to_user", _fake_push)
    monkeypatch.setattr(scheduler, "_nudged_ids", set())
    monkeypatch.setattr(scheduler, "_kst_now", lambda: datetime(2026, 11, 8, 10, 0, tzinfo=scheduler._KST))
    await scheduler.run_nudge_check_job(supabase=None, openai=None, http=None)
    await asyncio.gather(*list(scheduler._bg_tasks))
    return generated, pushes


async def test_nudge_job_sends_at_each_users_lead(monkeypatch):
    day = [
        _m("a", "u10", 10, 10),  # 10분 전 사용자 — 지금(10:00)이 정확히 10분 전
        _m("b", "u30", 10, 30),  # 30분 전 사용자 — 지금이 정확히 30분 전
        _m("c", "u15", 10, 30),  # 기본 15분 사용자 — 아직 30분 남아 보내지 않는다
    ]
    repo = _NudgeRepo(day, leads={"u10": 10, "u30": 30})
    generated, pushes = await _run_nudge_job(monkeypatch, repo)
    assert sorted(generated) == [("a", 10), ("b", 30)]
    assert sorted(u for u, _ in pushes) == ["u10", "u30"]
    assert sorted(n["schedule_id"] for n in repo.nudges) == ["a", "b"]


async def test_nudge_job_falls_back_to_15_when_settings_unknown(monkeypatch):
    day = [_m("a", "u10", 10, 10), _m("d", "u10", 10, 15)]
    generated, _ = await _run_nudge_job(monkeypatch, _NudgeRepo(day, leads={"u10": 10}, fail=True))
    assert generated == [("d", 15)]  # 설정을 못 읽으면 시점을 고정하던 때처럼 15분 전만
