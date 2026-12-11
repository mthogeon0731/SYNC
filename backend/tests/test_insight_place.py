"""인사이트 장소 검색 질의 선택·최근 일정 음식명·날짜 요일 재료 테스트 (네트워크 없음)."""
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import ai, context


def _queries(location, kind, category, hour, duration=1.0):
    return [(label, q) for label, q, _ in context.place_queries(location, kind, category, hour, duration)]


def test_place_queries_follow_kind_category_and_time():
    # 상호 식당: 메뉴·영업시간 하나만 (식사 시간이어도 보조 질의 없음)
    assert _queries("성수골곱창", "venue", "식사", 19.0) == [("장소", "성수골곱창 메뉴 특징 영업시간")]
    # 상호 백화점 12시: 행사·영업시간 + 근처 맛집 보조
    assert _queries("신세계백화점 강남점", "venue", "쇼핑", 12.0, 2.0) == [
        ("장소", "신세계백화점 강남점 영업시간 특징 행사 이벤트"),
        ("주변 후보(맛집)", "신세계백화점 강남점 근처 맛집 추천"),
    ]
    # 상호 서점 10시: 식사·카페 시간 아님 → 장소 정보만
    assert _queries("교보문고 광화문점", "venue", "여가", 10.0) == [("장소", "교보문고 광화문점 영업시간 특징 행사 이벤트")]
    # 상호 비식당 15시: 카페 시간 → 근처 카페 보조
    assert _queries("더현대 서울", "venue", "쇼핑", 15.0)[1] == ("주변 후보(카페)", "더현대 서울 근처 카페 추천")
    # 지역: 카테고리 우선, 없으면 시간대, 그 외 가볼 만한 곳
    assert _queries("신촌", "area", "식사", 19.0) == [("주변 후보(맛집)", "신촌 맛집 추천")]
    assert _queries("을지로입구역", "area", "카페", 15.0) == [("주변 후보(카페)", "을지로입구역 카페 추천")]
    assert _queries("신촌", "area", "여가", 19.0) == [("주변 후보(맛집)", "신촌 맛집 추천")]
    assert _queries("홍대", "area", "업무", 10.0) == [("주변 후보(가볼 만한 곳)", "홍대 가볼 만한 곳 추천")]
    # 장소 없음
    assert context.place_queries("", "venue", "식사", 12.0, 1.0) == []


class _Repo:
    async def recent_history(self, *, user_id, limit):
        return [
            {"title": "버거킹 점심", "category": "식사", "insight": None, "meal_habit": "햄버거"},
            {"title": "팀 회의", "category": "업무", "insight": None, "meal_habit": None},
        ]


async def test_history_lines_include_meal_name_when_present():
    text = await context.fetch_history(_Repo(), "u")
    assert "- 버거킹 점심 (식사 · 햄버거)" in text and "- 팀 회의 (업무)" in text


class _RatedRepo(_Repo):
    """별점 기록 1건 + 빈 LTM — 인사이트 입력 조립용."""

    async def get_recent_rated_schedules(self, *, user_id, limit=10):
        return [{"date": "2026-11-06", "category": "업무", "title": "그린마켓 2차 협상", "rating": 3,
                 "rating_note": "다음 주 화요일까지 회신하기로 함"}]

    async def get_user_ltm(self, *, user_id):
        return {}

    async def get_user_glossary(self, *, user_id):
        return []


async def test_happiness_lines_carry_weekday_and_counted_dates():
    # 기록 요일과 회고 속 상대 날짜의 M/D를 코드가 붙인다 — 모델이 ISO 날짜로 요일을 세다 틀리지 않게
    text = await context.fetch_happiness_report(_RatedRepo(), "u")
    assert '[2026-11-06(금)] 업무 | 그린마켓 2차 협상 | 별점: 3/5 | 회고: "다음 주 화요일(11/10)까지 회신하기로 함"' in text


async def test_insight_prompt_new_schedule_date_carries_weekday(monkeypatch):
    calls = []

    async def _capture(openai, **kwargs):
        calls.append(kwargs)
        return "ok"

    monkeypatch.setattr(ai, "_create_completion", _capture)
    await ai.generate_insight_text(openai=None, http=None, repo=_RatedRepo(), user_id="u",
                                   title="그린마켓 3차 미팅", date="2026-11-11", hour=11.0, duration=1.0, location="")
    assert "[새로운 일정] 그린마켓 3차 미팅 (2026-11-11(수))" in calls[0]["messages"][1]["content"]
