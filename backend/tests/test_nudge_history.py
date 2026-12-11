"""넛지 기록·관련 일정 붙이기 테스트 — 가짜 Supabase 클라이언트로 쿼리 조건과 결과 모양을 검증 (네트워크 없음)."""
import os
import sys

import pytest
from fastapi import HTTPException

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.repository import ScheduleRepository
from app.routers import nudges
from test_repository_idor import _FakeClient, _FakeResult

_N1 = {"id": "n1", "type": "meeting_prep", "content": "c1", "schedule_id": "s1", "created_at": "2026-11-08T03:19:00+00:00"}
_N2 = {"id": "n2", "type": "recovery", "content": "c2", "schedule_id": None, "created_at": "2026-11-07T03:00:00+00:00"}
_S1 = {"id": "s1", "title": "정하윤 심사역 2차 미팅", "date": "2026-11-08", "hour": 14.0}


def _calls(fake, name):
    return [(args, kwargs) for n, args, kwargs in fake.call_log if n == name]


async def test_read_nudges_are_mine_read_latest_first_with_schedule():
    fake = _FakeClient([_FakeResult([_N1, _N2]), _FakeResult([_S1])])

    rows = await ScheduleRepository(fake).get_read_nudges(user_id="u1")

    assert [r["id"] for r in rows] == ["n1", "n2"]
    assert rows[0]["schedule"] == {"title": "정하윤 심사역 2차 미팅", "date": "2026-11-08", "hour": 14.0}
    assert rows[1]["schedule"] is None
    # 넛지 쿼리: 본인 것·읽은 것·최신순·30건
    eq = [args for args, _ in _calls(fake, "eq")]
    assert ("user_id", "u1") in eq and ("is_read", True) in eq
    assert (("created_at",), {"desc": True}) in _calls(fake, "order")
    assert ((30,), {}) in _calls(fake, "limit")
    # 일정 쿼리: 본인 일정만, 넛지에 적힌 id만 한 번에
    tables = [args[0] for args, _ in _calls(fake, "table")]
    assert tables == ["nudges", "schedules"]
    assert eq.count(("user_id", "u1")) == 2
    assert _calls(fake, "in_") == [(("id", ["s1"]), {})]


async def test_pending_nudges_skip_schedule_lookup_without_ids():
    fake = _FakeClient([_FakeResult([_N2])])  # 응답이 하나뿐 — 일정 쿼리를 보내면 pop에서 실패한다

    rows = await ScheduleRepository(fake).get_pending_nudges(user_id="u1")

    assert rows == [{**_N2, "schedule": None}]
    assert ("is_read", False) in [args for args, _ in _calls(fake, "eq")]
    assert [args[0] for args, _ in _calls(fake, "table")] == ["nudges"]


async def test_deleted_schedule_becomes_none():
    fake = _FakeClient([_FakeResult([_N1]), _FakeResult([])])

    rows = await ScheduleRepository(fake).get_pending_nudges(user_id="u1")

    assert rows[0]["schedule"] is None


class _Repo:
    def __init__(self, rows=None, fail=False):
        self.rows, self.fail, self.called_with = rows or [], fail, None

    async def get_read_nudges(self, *, user_id):
        self.called_with = user_id
        if self.fail:
            raise RuntimeError("db down")
        return self.rows


async def test_history_route_returns_repo_rows_for_current_user():
    repo = _Repo(rows=[{**_N1, "schedule": None}])

    assert await nudges.get_nudge_history(repo=repo, user_id="u1") == [{**_N1, "schedule": None}]
    assert repo.called_with == "u1"


async def test_history_route_hides_db_error_as_500():
    with pytest.raises(HTTPException) as exc:
        await nudges.get_nudge_history(repo=_Repo(fail=True), user_id="u1")
    assert exc.value.status_code == 500
