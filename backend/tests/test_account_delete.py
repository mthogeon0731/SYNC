"""계정 삭제(DELETE /api/users/me) 테스트 — 본인 행만 지움·auth 사용자는 마지막·중간 실패 뒤 재호출 (네트워크 없음)."""
import os
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from supabase_auth.errors import AuthApiError

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.auth import get_current_user
from app.routers import users

_LEFT = {t: [{"user_id": "u2"}] for t in users._NO_FK_TABLES}  # 삭제 뒤 남아야 하는 것 = 다른 사용자 행


class _FakeDB:
    """테이블마다 u1·u2 행을 들고 delete().eq().execute()와 auth.admin.delete_user()를 흉내 낸다."""

    def __init__(self, fail=None):
        self.rows = {t: [{"user_id": "u1"}, {"user_id": "u2"}] for t in users._NO_FK_TABLES}
        self.fail = dict(fail or {})  # 단계 이름(테이블명 또는 "auth:<uid>") → 한 번 던질 예외
        self.log = []
        self.auth = SimpleNamespace(admin=SimpleNamespace(delete_user=self._delete_user))

    def _step(self, name):
        if name in self.fail:
            raise self.fail.pop(name)
        self.log.append(name)

    def table(self, name):
        db = self

        class _Query:
            def delete(self):
                return self

            def eq(self, col, val):
                self.col, self.val = col, val
                return self

            async def execute(self):
                db._step(name)
                db.rows[name] = [r for r in db.rows[name] if r[self.col] != self.val]

        return _Query()

    async def _delete_user(self, uid):
        self._step(f"auth:{uid}")


def test_route_is_delete_me_and_user_comes_from_token():
    route = next(r for r in users.router.routes if r.path == "/api/users/me")
    assert route.methods == {"DELETE"}
    assert any(d.call is get_current_user for d in route.dependant.dependencies)  # 남의 id를 받을 칸이 없다


async def test_deletes_own_rows_then_auth_user_last():
    db = _FakeDB()
    assert await users.delete_me(user_id="u1", db=db) == {"status": "deleted"}
    assert db.rows == _LEFT
    assert db.log == [*users._NO_FK_TABLES, "auth:u1"]


@pytest.mark.parametrize("step", ["push_subscriptions", "auth:u1"])
async def test_midway_failure_is_500_and_retry_finishes(step):
    db = _FakeDB(fail={step: RuntimeError("down")})
    with pytest.raises(HTTPException) as exc:
        await users.delete_me(user_id="u1", db=db)
    assert exc.value.status_code == 500 and "auth:u1" not in db.log

    assert await users.delete_me(user_id="u1", db=db) == {"status": "deleted"}
    assert db.rows == _LEFT and db.log[-1] == "auth:u1"


async def test_auth_user_already_gone_counts_as_deleted():
    db = _FakeDB(fail={"auth:u1": AuthApiError("User not found", 404, "user_not_found")})
    assert await users.delete_me(user_id="u1", db=db) == {"status": "deleted"}
    assert db.rows == _LEFT


async def test_other_auth_errors_are_500():
    db = _FakeDB(fail={"auth:u1": AuthApiError("not allowed", 403, "not_admin")})
    with pytest.raises(HTTPException) as exc:
        await users.delete_me(user_id="u1", db=db)
    assert exc.value.status_code == 500
