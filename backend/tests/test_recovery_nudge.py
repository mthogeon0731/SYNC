"""회복 넛지 — 연속 일정 판정·휴식 블록 생성·Push·중복 방지 테스트 (네트워크 없음)."""
import asyncio
import os
import sys
from datetime import datetime

import pytest

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core import scheduler
from app.db.repository import USER_SETTINGS_DEFAULTS


def _s(sid, hour, duration=1.0, category="업무", title=None):
    return {"id": sid, "user_id": "u", "date": "2026-11-08", "title": title or sid,
            "hour": hour, "duration": duration, "category": category}


A = _s("a", 13.0, title="투자사 IR 리허설")
B = _s("b", 14.0, title="팀 주간 회의")
C = _s("c", 15.0, title="정수민 대표 2차 미팅")  # 13:00~16:00 쉬는 시간 없이 3건 — C가 사슬의 끝
LUNCH = _s("l", 15.0, category="식사")
LATE = _s("z", 23.0, 0.9)


@pytest.mark.parametrize("rows, target, expected", [
    ([A, B, C], C, 16.0),                                                    # 3건 연속 + 뒤 15분 비어 있음 → 16:00
    ([B, C], C, None),                                                       # 2건은 기준 미달
    ([A, B, C, _s("d", 16 + 10 / 60)], C, None),                             # 10분 뒤 다음 일정 → 사슬이 이어지는 중
    ([A, B, C, _s("d", 16.25)], C, 16.0),                                    # 정확히 15분 빈 간격에는 들어간다
    ([A, B, C, _s("l", 16.0, category="식사")], C, None),                    # 바로 식사 → 이미 쉬는 시간
    ([A, _s("r", 14.0, 0.25, "휴식"), _s("b2", 14.25, 0.75), C], C, None),   # 사이에 휴식 → 사슬 끊김
    ([A, B, LUNCH], LUNCH, None),                                            # 끝나는 일정이 식사 → 대상 아님
    ([_s("x", 21.0), _s("y", 22.0), LATE], LATE, None),                      # 자정을 넘기는 블록은 만들지 않음
])
def test_recovery_slot(rows, target, expected):
    assert scheduler.recovery_slot(rows, target) == expected


class _Repo:
    """한 사람의 당일 일정. insert한 블록은 당일 일정에도 들어가 다음 판정에 보인다."""

    def __init__(self, day, settings=None, settings_fail=False):
        self.day = list(day)
        self.blocks, self.nudges = [], []
        self.settings, self.settings_fail = settings or {}, settings_fail

    async def get_upcoming_schedules_for_nudge(self, *, date, hour_gte, hour_lt, limit=500):
        return [r for r in self.day if hour_gte <= r["hour"] < hour_lt]

    async def get_settings_for_users(self, *, user_ids):
        if self.settings_fail:
            raise RuntimeError("db down")
        return {uid: {**USER_SETTINGS_DEFAULTS, **self.settings} for uid in user_ids}

    async def list_by_date(self, *, user_id, date):
        return sorted(self.day, key=lambda r: r["hour"])

    async def insert(self, record):
        self.blocks.append(record)
        self.day.append({**record, "id": f"rest-{len(self.blocks)}"})

    async def insert_nudge(self, **kwargs):
        self.nudges.append(kwargs)
        return kwargs


async def test_recovery_job_blocks_once_and_pushes(monkeypatch):
    repo, pushes = _Repo([A, B, C]), []

    async def _fake_push(*, repo, user_id, title, body):
        pushes.append((user_id, title, body))
        return 1

    monkeypatch.setattr(scheduler, "ScheduleRepository", lambda _client: repo)
    monkeypatch.setattr(scheduler, "send_push_to_user", _fake_push)
    # 16:00 정각(C 종료)과 1분 뒤 두 번 돈다 — 겹친 창·워커 재시작으로 다시 판정돼도 블록·넛지·Push는 한 번만
    for minute in (0, 1):
        monkeypatch.setattr(scheduler, "_kst_now", lambda m=minute: datetime(2026, 11, 8, 16, m, tzinfo=scheduler._KST))
        await scheduler.run_recovery_check_job(supabase=None)
        await asyncio.gather(*list(scheduler._bg_tasks))

    assert repo.blocks == [{
        "user_id": "u", "date": "2026-11-08", "title": "회복 휴식", "category": "휴식",
        "hour": 16.0, "duration": 0.25, "time_str": "16:00 - 16:15",
    }]
    content = ("13:00 '투자사 IR 리허설'부터 '정수민 대표 2차 미팅'까지 3건이 쉬는 시간 없이 이어졌습니다. "
               "16:00부터 15분을 휴식으로 막아 두었습니다.")
    assert repo.nudges == [{"user_id": "u", "nudge_type": "recovery", "content": content, "schedule_id": "c"}]
    assert pushes == [("u", "연속 일정 3건 뒤 15분 휴식을 잡아 두었습니다", content)]


@pytest.mark.parametrize("repo_kwargs", [
    {"settings": {"recovery_auto": False}},  # 회복 휴식 자동 추가를 끈 사용자
    {"settings_fail": True},                 # 설정을 못 읽으면 캘린더에 쓰지 않는다
])
async def test_recovery_job_skips_when_off_or_settings_unknown(monkeypatch, repo_kwargs):
    repo, pushes = _Repo([A, B, C], **repo_kwargs), []

    async def _fake_push(**kwargs):
        pushes.append(kwargs)
        return 1

    monkeypatch.setattr(scheduler, "ScheduleRepository", lambda _client: repo)
    monkeypatch.setattr(scheduler, "send_push_to_user", _fake_push)
    monkeypatch.setattr(scheduler, "_kst_now", lambda: datetime(2026, 11, 8, 16, 0, tzinfo=scheduler._KST))
    await scheduler.run_recovery_check_job(supabase=None)
    await asyncio.gather(*list(scheduler._bg_tasks))

    assert (repo.blocks, repo.nudges, pushes) == ([], [], [])
