"""일정 파싱 관용 검증·요청 검증·Ghost Block 수락/재추천·리포트 조회 회귀 테스트 (네트워크 없음)."""
import os
import sys

import pytest
from pydantic import ValidationError

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models.schemas import ParsedScheduleData, ScheduleCreateRequest
from app.routers import reports, schedules


def test_parsed_schedule_keeps_people_when_ai_types_drift():
    # 기존: 필드 하나만 타입이 어긋나도 전체가 기본값으로 폴백 → 동행인·카테고리 유실
    parsed = ParsedScheduleData.model_validate_json(
        '{"title": "투자 미팅", "location": null, "address": 123,'
        ' "withWho": ["김대표", "이팀장"], "category": "업무", "physical_status": 10}'
    )
    assert parsed.with_who == "김대표, 이팀장"
    assert parsed.category == "업무" and parsed.location == "" and parsed.address == "123"


@pytest.mark.parametrize("raw, expected", [('"area"', "area"), ('"venue"', "venue"), ('"지역"', ""), ("null", ""), ("7", "")])
def test_parsed_location_kind_tolerates_unknown_values(raw, expected):
    # 장소 유형은 venue/area만 허용하고, 그 외 값·누락은 ""로 — 이 필드 하나로 파싱 전체가 폴백되면 안 된다
    parsed = ParsedScheduleData.model_validate_json(f'{{"title": "신촌에서 저녁", "location": "신촌", "location_kind": {raw}}}')
    assert parsed.location_kind == expected and parsed.location == "신촌"
    assert ParsedScheduleData.model_validate_json('{"title": "x"}').location_kind == ""


@pytest.mark.parametrize("bad", [{"hour": "abc"}, {"hour": "nan"}, {"hour": 24}, {"duration": 0}, {"date": "2026-02-31"}])
def test_create_request_rejects_invalid_time_instead_of_midnight(bad):
    payload = {"title": "x", "hour": 9, "duration": 1, "date": "2026-11-05", **bad}
    with pytest.raises(ValidationError):
        ScheduleCreateRequest(**payload)
    assert ScheduleCreateRequest(title="x", hour="09:30:00", duration=1, date="2026-11-05").hour == 9.5


class _Repo:
    def __init__(self, unfinished=(), today=(), original=None, report=None):
        self.unfinished, self.today, self.original, self.report = list(unfinished), list(today), original, report
        self.inserted = []

    async def get_unrated_schedules_for_date(self, *, user_id, date):
        return self.unfinished

    async def list_by_date(self, *, user_id, date):
        return self.today

    async def get_schedule(self, *, user_id, schedule_id):
        return self.original

    async def insert(self, record):
        self.inserted.append(record)

    async def get_latest_happiness_report(self, *, user_id):
        return self.report


class _NoAI:
    """호출되면 실패 — 재추천 대상이 없으면 LLM을 부르지 않아야 함."""
    def __getattr__(self, name):
        raise AssertionError("OpenAI가 호출되면 안 됩니다")


async def test_accepted_ghost_block_is_not_suggested_again():
    repo = _Repo(unfinished=[{"id": "u1", "title": "IR 덱 수정"}], today=[{"title": "IR 덱 수정", "hour": 9.0, "duration": 2.0}])
    assert await schedules.get_schedule_suggestions(repo=repo, openai=_NoAI(), user_id="u", date="2026-11-05") == []


async def test_rest_blocks_are_not_suggested_as_unfinished():
    # 회복 넛지가 넣은 '회복 휴식'은 미평가·비구글이라 다음 날 미완료 일정으로 재추천되던 경로 — LLM을 부르지 않아야 함
    repo = _Repo(unfinished=[{"id": "r1", "title": "회복 휴식", "category": "휴식"}])
    assert await schedules.get_schedule_suggestions(repo=repo, openai=_NoAI(), user_id="u", date="2026-11-08") == []


async def test_accept_copies_people_and_place_from_original():
    original = {"with_who": "김대표", "location": "강남역", "address": "서울 강남구", "dest_lat": 37.5, "dest_lng": 127.0, "memo": "비공개"}
    repo = _Repo(original=original)
    req = ScheduleCreateRequest(title="IR 미팅", hour=10, duration=1, date="2026-11-05", original_id="u1")
    await schedules.create_schedule_direct(req=req, repo=repo, user_id="u")
    saved = repo.inserted[0]
    assert saved["with_who"] == "김대표" and saved["location"] == "강남역" and saved["dest_lat"] == 37.5
    assert "memo" not in saved


async def test_get_report_returns_latest_or_null():
    assert await reports.get_latest_happiness_report(repo=_Repo(), user_id="u") is None
    row = {"report_content": "• 요약", "key_insights": {"record_count": 4, "trend": [{"day": "월", "score": 4.0}], "radar": []}}
    res = await reports.get_latest_happiness_report(repo=_Repo(report=row), user_id="u")
    assert res.report == "• 요약" and res.record_count == 4 and res.trend[0]["day"] == "월"


def test_report_stats_are_computed_in_code_not_by_model():
    # 리포트 프롬프트의 건수·평균은 모델 산술 대신 코드 집계([집계])를 쓴다 — 시간대·동행 버킷 확인
    records = [
        {"hour": 9.0, "rating": 5, "category": "업무", "with_who": "이팀장"},
        {"hour": 15.0, "rating": 2, "category": "업무"},
        {"hour": 20.0, "rating": 4, "category": "휴식"},
    ]
    stats = reports._build_stats(records)
    assert "전체 3건 평균 3.7" in stats and "4점 이상 2건 | 2.5점 이하 1건" in stats
    assert "오전 1건 평균 5.0" in stats and "오후 1건 평균 2.0" in stats and "저녁 1건 평균 4.0" in stats
    assert "함께 1건 평균 5.0" in stats and "혼자 2건 평균 3.0" in stats
    assert "[집계" in reports._build_user_prompt(records) and reports._build_stats([]) == ""
