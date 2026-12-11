"""주 단위 행복 리포트 — 주 맞춤·통계·GET/POST 갈래·저장소 쿼리 조건 테스트 (네트워크·AI 호출 없음)."""
import os
import sys
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.repository import ScheduleRepository
from app.routers import reports
from test_repository_idor import _FakeClient, _FakeResult

TODAY = date(2026, 11, 9)  # 월요일 — 지난 주는 11/2(월)~11/8(일)


def _r(day, rating, **kw):
    return {"date": f"2026-11-0{day}", "rating": rating, "hour": 10.0, "title": "t", "category": "업무", **kw}


# 11/2(월) 4.0·5.0, 11/4(수) 2.0, 11/8(일) 3.0
RECORDS = [_r(2, 4.0), _r(2, 5.0), _r(4, 2.0), _r(8, 3.0)]


@pytest.mark.parametrize("start, expected", [
    (date(2026, 11, 5), (date(2026, 11, 2), date(2026, 11, 8))),   # 목요일 → 그 주 월~일
    (date(2026, 11, 2), (date(2026, 11, 2), date(2026, 11, 8))),   # 월요일 그대로
    (None, (date(2026, 11, 2), date(2026, 11, 8))),                # 생략 → 지난 주
])
def test_week_of(start, expected):
    assert reports._week_of(start, TODAY) == expected


def test_week_of_default_on_sunday_is_last_finished_week():
    # 일요일(11/15)에는 이번 주가 아직 진행 중이라 기본은 그 전 주
    assert reports._week_of(None, date(2026, 11, 15)) == (date(2026, 11, 2), date(2026, 11, 8))


def test_week_stats_counts_by_code():
    s = reports._week_stats(RECORDS)
    assert s["record_count"] == 4 and s["avg_rating"] == 3.5 and s["days_rated"] == 3
    trend = {t["day"]: (t["score"], t["count"]) for t in s["trend"]}
    assert trend == {"월": (4.5, 2), "화": (0.0, 0), "수": (2.0, 1), "목": (0.0, 0), "금": (0.0, 0), "토": (0.0, 0), "일": (3.0, 1)}
    assert len(s["radar"]) == 5


def test_week_stats_avg_keeps_precision():
    # 평균 11/3(3.67)을 3.7로 줄여 저장하면 화면 점수가 74가 된다 (정답 73)
    s = reports._week_stats([_r(2, 4.0), _r(2, 3.5), _r(3, 3.5)])
    assert s["avg_rating"] == pytest.approx(11 / 3)


class _Repo:
    def __init__(self, records=(), row=None, fail_insert=False):
        self.records, self.row, self.fail_insert = list(records), row, fail_insert
        self.inserted, self.record_calls = [], []

    async def get_rated_records_between(self, *, user_id, start, end):
        self.record_calls.append((user_id, start, end))
        return self.records

    async def get_week_happiness_report(self, *, user_id, week_start):
        return self.row

    async def insert_happiness_report(self, *, data):
        if self.fail_insert:
            raise RuntimeError("db down")
        self.inserted.append(data)


@pytest.fixture
def fixed(monkeypatch):
    """오늘 = 2026-11-09(월), AI 호출은 가짜 — 호출 횟수를 센다."""
    calls = []

    async def fake_completion(client, **kwargs):
        calls.append(kwargs)
        return "  첫 줄 발견\n\n• 높았던 순간 — 월요일 미팅  "

    monkeypatch.setattr(reports, "kst_today", lambda: TODAY)
    monkeypatch.setattr(reports, "_create_completion", fake_completion)
    monkeypatch.setattr(reports, "get_settings", lambda: SimpleNamespace(ai_model="test-model"))
    return calls


async def test_get_returns_week_report_and_live_count(fixed):
    row = {"report_content": "본문", "created_at": "2026-11-09T04:26:00+00:00",
           "key_insights": {"scope": "week", **reports._week_stats(RECORDS)}}
    repo = _Repo(records=RECORDS, row=row)

    res = await reports.get_week_happiness_report(repo=repo, user_id="u1", start=None)

    assert (res.week_start, res.week_end, res.in_progress, res.rated_count) == ("2026-11-02", "2026-11-08", False, 4)
    assert res.report.content == "본문" and res.report.avg_rating == 3.5 and res.report.days_rated == 3
    assert repo.record_calls == [("u1", "2026-11-02", "2026-11-08")]


async def test_get_without_report_and_current_week_in_progress(fixed):
    res = await reports.get_week_happiness_report(repo=_Repo(records=RECORDS[:1]), user_id="u1", start=date(2026, 11, 11))
    assert (res.week_start, res.in_progress, res.rated_count, res.report) == ("2026-11-09", True, 1, None)


async def test_post_rejects_week_in_progress_without_ai(fixed):
    repo = _Repo(records=RECORDS)
    with pytest.raises(HTTPException) as exc:
        await reports.generate_week_happiness_report(repo=repo, openai=None, user_id="u1", start=TODAY)
    assert exc.value.status_code == 409 and "일요일" in exc.value.detail
    assert fixed == [] and repo.inserted == [] and repo.record_calls == []


async def test_post_under_three_ratings_skips_ai_and_save(fixed):
    repo = _Repo(records=RECORDS[:2])
    res = await reports.generate_week_happiness_report(repo=repo, openai=None, user_id="u1", start=None)
    assert res.report is None and res.rated_count == 2
    assert fixed == [] and repo.inserted == []


async def test_post_generates_saves_week_scope_and_stats(fixed):
    repo = _Repo(records=RECORDS)

    res = await reports.generate_week_happiness_report(repo=repo, openai=None, user_id="u1", start=date(2026, 11, 4))

    assert len(fixed) == 1 and fixed[0]["model"] == "test-model"
    saved = repo.inserted[0]
    assert (saved["user_id"], saved["week_start_date"], saved["week_end_date"]) == ("u1", "2026-11-02", "2026-11-08")
    assert saved["key_insights"]["scope"] == "week" and saved["key_insights"]["record_count"] == 4
    assert saved["report_content"] == "첫 줄 발견\n\n• 높았던 순간 — 월요일 미팅"
    assert res.report.content == saved["report_content"] and res.report.created_at == saved["created_at"]
    assert res.report.trend[0] == {"day": "월", "score": 4.5, "count": 2}


async def test_post_save_failure_still_returns_report(fixed):
    res = await reports.generate_week_happiness_report(repo=_Repo(records=RECORDS, fail_insert=True), openai=None, user_id="u1", start=None)
    assert res.report is not None and res.report.record_count == 4


async def test_post_ai_failure_is_500(fixed, monkeypatch):
    async def boom(client, **kwargs):
        raise RuntimeError("openai down")

    monkeypatch.setattr(reports, "_create_completion", boom)
    repo = _Repo(records=RECORDS)
    with pytest.raises(HTTPException) as exc:
        await reports.generate_week_happiness_report(repo=repo, openai=None, user_id="u1", start=None)
    assert exc.value.status_code == 500 and repo.inserted == []


def _calls(fake, name):
    return [(args, kwargs) for n, args, kwargs in fake.call_log if n == name]


async def test_repo_rated_records_between_filters_owner_range_and_rating():
    fake = _FakeClient([_FakeResult(RECORDS)])

    rows = await ScheduleRepository(fake).get_rated_records_between(user_id="u1", start="2026-11-02", end="2026-11-08")

    assert rows == RECORDS
    assert ("user_id", "u1") in [a for a, _ in _calls(fake, "eq")]
    assert _calls(fake, "gte") == [(("date", "2026-11-02"), {})] and _calls(fake, "lte") == [(("date", "2026-11-08"), {})]
    assert (("rating", "not.is", "null"), {}) in _calls(fake, "filter")
    assert _calls(fake, "limit")  # 하드 상한


async def test_repo_week_report_only_week_scope_latest():
    fake = _FakeClient([_FakeResult([])])

    assert await ScheduleRepository(fake).get_week_happiness_report(user_id="u1", week_start="2026-11-02") is None
    eq = [a for a, _ in _calls(fake, "eq")]
    assert ("user_id", "u1") in eq and ("week_start_date", "2026-11-02") in eq
    assert (("key_insights->>scope", "eq", "week"), {}) in _calls(fake, "filter")
    assert (("created_at",), {"desc": True}) in _calls(fake, "order") and ((1,), {}) in _calls(fake, "limit")
