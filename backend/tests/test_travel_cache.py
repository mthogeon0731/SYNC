"""이동 시간 캐시 — 같은 좌표 쌍은 Tmap을 다시 부르지 않는다 (네트워크·DB 호출 없음)."""
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.repository import ScheduleRepository
from app.routers import navigation
from app.services import mobility_engine
from app.services.mobility_engine import Coords, build_mobility_plan
from test_repository_idor import _FakeClient, _FakeResult

A = Coords(lat=37.566535, lng=126.977969)
B = Coords(lat=37.497942, lng=127.027621)

_FULL = {
    "walk": {"minutes": 120, "meters": 9000},
    "transit": {"minutes": 35, "summary": "지하철 2호선"},
    "drive": {"minutes": 25, "meters": 11000},
}


class _Cache:
    """travel_time_cache 흉내 — 유효 기간은 저장만 하고 판정은 저장소(쿼리) 몫이라 여기선 보지 않는다."""

    def __init__(self, fail=False):
        self.rows, self.fail = {}, fail

    async def get_travel_times(self, *, route_key):
        if self.fail:
            raise RuntimeError("relation travel_time_cache does not exist")
        row = self.rows.get(route_key)
        return row["modes"] if row else None

    async def upsert_travel_times(self, *, route_key, modes, expires_at):
        if self.fail:
            raise RuntimeError("relation travel_time_cache does not exist")
        self.rows[route_key] = {"modes": modes, "expires_at": expires_at}

    async def get_transport_history(self, *, user_id):
        return []


@pytest.fixture
def tmap(monkeypatch):
    """Tmap 호출 함수 3개를 가짜로 바꾸고 호출 횟수를 센다. results를 바꾸면 수단별 응답이 바뀐다."""
    state = SimpleNamespace(calls=[], results=dict(_FULL))

    def fake(mode):
        async def fetch(http, **kwargs):
            state.calls.append(mode)
            return state.results[mode]
        return fetch

    monkeypatch.setattr(mobility_engine, "fetch_walking_time", fake("walk"))
    monkeypatch.setattr(mobility_engine, "fetch_transit_time", fake("transit"))
    monkeypatch.setattr(mobility_engine, "fetch_driving_time", fake("drive"))
    return state


def _plan(cache, origin=A, destination=B, history=()):
    return build_mobility_plan(
        None, origin=origin, destination=destination, tmap_api_key="k",
        mode_history=list(history), cache=cache,
    )


async def test_same_coords_call_tmap_once(tmap):
    cache = _Cache()
    first = await _plan(cache)
    second = await _plan(cache)
    assert sorted(tmap.calls) == ["drive", "transit", "walk"]  # 수단별 1회씩, 두 번째 요청은 0회
    assert second.cards == first.cards


async def test_key_rounds_to_4_decimals(tmap):
    cache = _Cache()
    await _plan(cache)
    await _plan(cache, origin=Coords(lat=A.lat + 0.00001, lng=A.lng))  # 약 1m 차이 → 같은 키
    assert len(tmap.calls) == 3
    assert list(cache.rows) == ["37.5665,126.9780>37.4979,127.0276"]
    await _plan(cache, origin=B, destination=A)  # 방향이 다르면 다른 키
    assert len(tmap.calls) == 6


async def test_all_failed_is_not_stored(tmap):
    tmap.results = {"walk": None, "transit": None, "drive": None}
    cache = _Cache()
    plan = await _plan(cache)
    assert plan.cards == [] and cache.rows == {}
    await _plan(cache)
    assert len(tmap.calls) == 6  # 실패가 굳지 않고 다시 Tmap을 부른다


async def test_ttl_full_7_days_partial_1_day(tmap):
    cache = _Cache()
    now = datetime.now(timezone.utc)
    await _plan(cache)
    tmap.results = {**_FULL, "transit": None}
    await _plan(cache, origin=B, destination=A)
    full, partial = (row["expires_at"] - now for row in cache.rows.values())
    assert timedelta(days=7) <= full < timedelta(days=7, minutes=1)
    assert timedelta(days=1) <= partial < timedelta(days=1, minutes=1)


async def test_preferred_mode_is_not_cached(tmap):
    cache = _Cache()
    by_drive = await _plan(cache, history=["drive"] * 10)
    by_transit = await _plan(cache, history=["transit"] * 10)  # 캐시 적중이어도 이력대로 다시 고른다
    assert (by_drive.preferred_mode, by_transit.preferred_mode) == ("drive", "transit")
    assert len(tmap.calls) == 3
    assert "preferred" not in str(cache.rows)


async def test_cache_failure_falls_back_to_tmap(tmap):
    plan = await _plan(_Cache(fail=True))  # 테이블 미적용·DB 장애 — 캐시 없이 동작
    assert len(plan.cards) == 3 and len(tmap.calls) == 3


async def test_between_endpoint_uses_cache(tmap, monkeypatch):
    monkeypatch.setattr(navigation, "get_settings", lambda: SimpleNamespace(tmap_api_key="k"))
    cache = _Cache()
    req = navigation.BetweenRequest(from_lat=A.lat, from_lng=A.lng, to_lat=B.lat, to_lng=B.lng)
    first = await navigation.get_navigation_between(req, repo=cache, http=None, user_id="u1")
    second = await navigation.get_navigation_between(req, repo=cache, http=None, user_id="u1")
    assert len(tmap.calls) == 3 and len(cache.rows) == 1
    assert first == second == {"preferred_mode": "drive", "minutes": 25, "label": "자차", "icon": "🚗"}


async def test_gps_endpoint_never_touches_cache(tmap, monkeypatch):
    """/api/navigation은 출발지가 기기 GPS다 — 좌표를 DB에 남기지 않도록 캐시 조회·저장을 모두 하지 않는다."""
    monkeypatch.setattr(navigation, "get_settings", lambda: SimpleNamespace(tmap_api_key="k"))

    touched = []  # 엔진이 캐시 예외를 삼키므로 예외 대신 호출 기록으로 판정한다

    class _SpyRepo(_Cache):
        async def get_travel_times(self, **kwargs):
            touched.append("get")
            return await super().get_travel_times(**kwargs)

        async def upsert_travel_times(self, **kwargs):
            touched.append("upsert")
            await super().upsert_travel_times(**kwargs)

    repo = _SpyRepo()
    # 같은 좌표가 /between으로 이미 저장돼 있어도 GPS 경로는 읽지 않는다
    repo.rows["37.5665,126.9780>37.4979,127.0276"] = {"modes": _FULL, "expires_at": None}
    req = navigation.NavigationRequest(origin_lat=A.lat, origin_lng=A.lng, dest_lat=B.lat, dest_lng=B.lng)
    nav = await navigation.get_navigation(req, repo=repo, http=None, user_id="u1")
    await navigation.get_navigation(req, repo=repo, http=None, user_id="u1")
    assert touched == []
    assert len(tmap.calls) == 6 and len(repo.rows) == 1  # 요청마다 Tmap 3회, 새 행 없음
    assert nav == {
        "walking": {"minutes": 120, "meters": 9000},
        "transit": {"minutes": 35, "summary": "지하철 2호선"},
        "driving": {"minutes": 25, "meters": 11000},
        "preferred_mode": "drive",
    }


# ── 저장소 ───────────────────────────────────────────────────────
def _calls(fake, name):
    return [(args, kwargs) for n, args, kwargs in fake.call_log if n == name]


async def test_repo_get_filters_key_and_expiry():
    fake = _FakeClient([_FakeResult([{"modes": _FULL}])])
    assert await ScheduleRepository(fake).get_travel_times(route_key="k1") == _FULL
    assert (("route_key", "k1"), {}) in _calls(fake, "eq")
    (column, cutoff), _ = _calls(fake, "gt")[0]
    assert column == "expires_at"
    assert abs(datetime.fromisoformat(cutoff) - datetime.now(timezone.utc)) < timedelta(minutes=1)


async def test_repo_get_miss_is_none():
    assert await ScheduleRepository(_FakeClient([_FakeResult([])])).get_travel_times(route_key="k1") is None


async def test_repo_upsert_payload():
    fake = _FakeClient([_FakeResult([])])
    expires = datetime(2026, 11, 18, tzinfo=timezone.utc)
    await ScheduleRepository(fake).upsert_travel_times(route_key="k1", modes=_FULL, expires_at=expires)
    (payload,), kwargs = _calls(fake, "upsert")[0]
    assert payload == {"route_key": "k1", "modes": _FULL, "expires_at": "2026-11-18T00:00:00+00:00"}
    assert kwargs == {"on_conflict": "route_key"}
