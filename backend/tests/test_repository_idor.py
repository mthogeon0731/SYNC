"""app/db/repository.py IDOR 방어 테스트.

실제 Supabase 클라이언트 대신, 체이닝 호출을 기록하는 가짜 쿼리 빌더를 사용해
모든 쓰기/삭제 경로에 user_id 필터가 실제로 전달되는지 검증한다.
"""
import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.repository import ScheduleRepository


class _FakeResult:
    def __init__(self, data):
        self.data = data


class _FakeQuery:
    def __init__(self, response_queue, call_log):
        self._response_queue = response_queue
        self._call_log = call_log

    def __getattr__(self, name):
        def method(*args, **kwargs):
            self._call_log.append((name, args, kwargs))
            return self
        return method

    async def execute(self):
        return self._response_queue.pop(0)


class _FakeClient:
    """table() 호출마다 새 빌더를 반환하되, execute() 응답은 순서대로 소비."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.call_log = []

    def table(self, name):
        self.call_log.append(("table", (name,), {}))
        return _FakeQuery(self._responses, self.call_log)

    def _eq_calls(self):
        return [args for name, args, _ in self.call_log if name == "eq"]


async def test_update_filters_by_user_id():
    fake = _FakeClient([_FakeResult([{"id": "sched-1"}])])
    repo = ScheduleRepository(fake)

    count = await repo.update(user_id="user-1", schedule_id="sched-1", data={"title": "new"})

    assert count == 1
    eq_calls = fake._eq_calls()
    assert ("id", "sched-1") in eq_calls
    assert ("user_id", "user-1") in eq_calls


async def test_update_returns_zero_when_no_rows_affected():
    fake = _FakeClient([_FakeResult([])])
    repo = ScheduleRepository(fake)

    count = await repo.update(user_id="user-1", schedule_id="not-mine", data={"title": "x"})

    assert count == 0


async def test_delete_filters_by_user_id():
    fake = _FakeClient([_FakeResult([{"id": "sched-1"}])])
    repo = ScheduleRepository(fake)

    count = await repo.delete(user_id="user-1", schedule_id="sched-1")

    assert count == 1
    eq_calls = fake._eq_calls()
    assert ("id", "sched-1") in eq_calls
    assert ("user_id", "user-1") in eq_calls


async def test_bulk_resequence_blocks_unauthorized_ids():
    fake = _FakeClient([
        _FakeResult([{"id": "owned-1"}]),  # Step 1: 소유권 검증 — owned-1만 본인 소유
        _FakeResult([{"id": "owned-1"}]),  # Step 2: upsert 결과
    ])
    repo = ScheduleRepository(fake)

    updated_count, unauthorized = await repo.bulk_resequence(
        user_id="user-1",
        items=[
            {"id": "owned-1", "hour": 10.0},
            {"id": "not-owned", "hour": 11.0},
        ],
    )

    assert updated_count == 1
    assert unauthorized == ["not-owned"]


async def test_delete_push_subscription_filters_by_user_id():
    """오늘 수정된 IDOR 가드 — endpoint뿐 아니라 user_id도 함께 필터되는지 확인."""
    fake = _FakeClient([_FakeResult([])])
    repo = ScheduleRepository(fake)

    await repo.delete_push_subscription(user_id="user-1", endpoint="https://push.example/abc")

    eq_calls = fake._eq_calls()
    assert ("user_id", "user-1") in eq_calls
    assert ("endpoint", "https://push.example/abc") in eq_calls
