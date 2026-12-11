"""미팅 준비 넛지 입력 조립 — [당일 인접 일정] 섹션 유무 테스트 (네트워크 없음)."""
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import ai
from app.services.context import fetch_meeting_history


class _Completions:
    def __init__(self):
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        message = type("Message", (), {"content": "ok"})()
        choice = type("Choice", (), {"message": message})()
        return type("Response", (), {"choices": [choice]})()


class _FakeOpenAI:
    def __init__(self):
        self.chat = type("Chat", (), {})()
        self.chat.completions = _Completions()


class _FakeRepo:
    """LTM·과거 만남은 비우고 당일 일정(list_by_date)만 준비된 값으로 돌려준다."""

    def __init__(self, today):
        self.today = today

    async def get_user_ltm(self, *, user_id):
        return {}

    async def get_user_glossary(self, *, user_id):
        return []

    async def recent_history(self, **kwargs):
        return []

    async def get_recent_meetings_with(self, **kwargs):
        return []

    async def list_by_date(self, *, user_id, date):
        return self.today


MEETING = {"id": "m1", "user_id": "u", "title": "정수민 대표 2차 미팅", "with_who": "정수민 대표",
           "date": "2026-11-05", "hour": 15.0, "duration": 1.0, "category": "업무"}


async def _user_prompt(monkeypatch, today):
    async def _no_search(http, name):
        return "검색 결과 없음"

    monkeypatch.setattr(ai, "fetch_person_info", _no_search)
    fake = _FakeOpenAI()
    await ai.generate_meeting_prep_nudge(openai=fake, http=None, repo=_FakeRepo(today), user_id="u", schedule=MEETING)
    return fake.chat.completions.calls[0]["messages"][1]["content"]


async def test_adjacent_schedules_section_only_when_something_precedes_the_meeting(monkeypatch):
    today = [
        {"id": "a", "title": "아침 러닝", "category": "운동", "hour": 7.0, "duration": 1.0},      # 08:00 종료 — 3시간 밖
        {"id": "w", "title": "제품 워크샵", "category": "업무", "hour": 9.0, "duration": 3.5},    # 12:30 종료 — 3시간 안
        {"id": "b", "title": "투자사 IR 리허설", "category": "업무", "hour": 13.0, "duration": 1.0},
        {"id": "c", "title": "팀 주간 회의", "category": "업무", "hour": 14.0, "duration": 1.0},
        MEETING,                                                                                   # 자기 자신 — 마지막 줄에 표시
        {"id": "d", "title": "저녁 식사", "category": "식사", "hour": 18.0, "duration": 1.0},      # 미팅 이후 — 제외
    ]
    prompt = await _user_prompt(monkeypatch, today)
    section = prompt.split("[당일 인접 일정]\n")[1].split("\n\n")[0]
    assert section.splitlines() == [
        "- 09:00~12:30 [업무] 제품 워크샵",
        "- 13:00~14:00 [업무] 투자사 IR 리허설",
        "- 14:00~15:00 [업무] 팀 주간 회의",
        "- 15:00~16:00 [업무] 정수민 대표 2차 미팅 (이 미팅)",
        # 워크샵은 13:00과 30분 떨어져 사슬에 들지 않음 → 건수는 코드가 센다 (모델 산술 금지)
        "연속: 바로 앞 2건(투자사 IR 리허설 13:00, 팀 주간 회의 14:00)이 15분 이하 간격으로 이어짐",
    ]
    assert "아침 러닝" not in prompt and "저녁 식사" not in prompt

    # 사이에 휴식(비업무)이 끼면 사슬이 끊긴다 → 앞 업무 일정이 2건이어도 '연속: 없음'
    rested = [
        {"id": "b", "title": "투자사 IR 리허설", "category": "업무", "hour": 13.0, "duration": 1.0},
        {"id": "r", "title": "휴식", "category": "휴식", "hour": 14.0, "duration": 0.25},
        {"id": "c", "title": "팀 주간 회의", "category": "업무", "hour": 14.25, "duration": 0.75},
        MEETING,
    ]
    prompt = await _user_prompt(monkeypatch, rested)
    assert "- 14:00~14:15 [휴식] 휴식" in prompt and "연속: 없음" in prompt

    # 앞 일정이 없으면 섹션 자체가 빠진다 (없는 피로를 만들 입력을 주지 않음)
    prompt = await _user_prompt(monkeypatch, [MEETING])
    assert "[당일 인접 일정]" not in prompt and "(이 미팅)" not in prompt


class _MeetingsRepo:
    """get_recent_meetings_with를 ilike('%이름%')처럼 흉내 낸다 (날짜 최신순, 5건)."""

    def __init__(self, rows):
        self.rows = rows
        self.searched = []

    async def get_recent_meetings_with(self, *, user_id, name, until_date, exclude_id=None, limit=5):
        self.searched.append(name)
        hits = [r for r in self.rows if name.lower() in (r.get("with_who") or "").lower()
                and r["date"] <= until_date and r["id"] != exclude_id]
        return sorted(hits, key=lambda r: r["date"], reverse=True)[:limit]


PEOPLE = {"정하윤심사역": {"name": "정하윤 심사역", "org": "노바브릿지벤처스"}}
ROWS = [
    {"id": "1", "date": "2026-10-28", "title": "1차 미팅", "with_who": "정하윤 심사역",
     "rating": 3, "rating_note": "월별 리텐션 데이터 요청"},
    {"id": "2", "date": "2026-11-01", "title": "알파 IR", "with_who": "알파벤처스 정하윤 심사역"},
    {"id": "3", "date": "2026-11-03", "title": "노바 파트너 미팅", "with_who": "김대표, 노바브릿지벤처스 정하윤 심사역"},
]


async def test_meeting_history_widens_company_prefixed_name_without_namesakes():
    repo = _MeetingsRepo(ROWS)
    text = await fetch_meeting_history(
        repo, "u", ["노바브릿지벤처스 정하윤 심사역"], until_date="2026-11-08", people=PEOPLE)
    assert repo.searched == ["정하윤 심사역"]  # 회사명 없이 적은 지난 기록까지 찾도록 기억 속 이름으로
    assert '1차 미팅 | 동행: 정하윤 심사역 | 별점 3/5 | 회고: "월별 리텐션 데이터 요청"' in text
    assert "노바 파트너 미팅" in text and "알파 IR" not in text  # 동명 다른 회사는 빠진다

    # 인물 기억을 넘기지 않으면 예전처럼 적힌 이름 그대로 찾는다
    repo = _MeetingsRepo(ROWS)
    text = await fetch_meeting_history(repo, "u", ["노바브릿지벤처스 정하윤 심사역"], until_date="2026-11-08")
    assert repo.searched == ["노바브릿지벤처스 정하윤 심사역"] and text.startswith("- 2026-11-03(화) 노바 파트너 미팅")
    assert "1차 미팅" not in text

    # 회고 속 상대 날짜에는 그 만남 날짜(10/28 수)에서 센 M/D가 붙는다
    rows = [{**ROWS[0], "rating_note": "다음 주 화요일까지 데이터 전달"}]
    text = await fetch_meeting_history(_MeetingsRepo(rows), "u", ["정하윤 심사역"], until_date="2026-11-08")
    assert '회고: "다음 주 화요일(11/3)까지 데이터 전달"' in text


async def test_meeting_prep_finds_memory_when_company_is_prefixed(monkeypatch):
    searched = []

    async def _search(http, name):
        searched.append(name)
        return "검색 결과 없음"

    class _Repo(_FakeRepo):
        async def get_user_ltm(self, *, user_id):
            return {"people": {"정하윤심사역": {"name": "정하윤 심사역", "org": "노바브릿지벤처스",
                                             "facts": ["후속: 월별 리텐션 데이터 전달"]}}}

        async def get_recent_meetings_with(self, **kwargs):
            return await _MeetingsRepo(ROWS).get_recent_meetings_with(**kwargs)

    monkeypatch.setattr(ai, "fetch_person_info", _search)
    fake = _FakeOpenAI()
    meeting = {**MEETING, "title": "노바브릿지벤처스 정하윤 심사역 2차 미팅",
               "with_who": "노바브릿지벤처스 정하윤 심사역", "date": "2026-11-08"}
    await ai.generate_meeting_prep_nudge(openai=fake, http=None, repo=_Repo([]), user_id="u", schedule=meeting)
    prompt = fake.chat.completions.calls[0]["messages"][1]["content"]

    assert searched == ["정하윤 심사역 노바브릿지벤처스"]  # 회사명이 겹치지 않고, 회사명 없이 적은 때와 같은 검색어
    assert "날짜: 2026-11-08(일)\n" in prompt  # 미팅 날짜·요일 — 회고 속 상대 날짜의 도착점
    assert "정하윤 심사역 (노바브릿지벤처스) | 사실: 후속: 월별 리텐션 데이터 전달" in prompt
    assert '회고: "월별 리텐션 데이터 요청"' in prompt and "알파 IR" not in prompt


async def test_system_prompt_follows_user_lead_minutes(monkeypatch):
    async def _no_search(http, name):
        return "검색 결과 없음"

    monkeypatch.setattr(ai, "fetch_person_info", _no_search)
    prompts = {}
    for lead in (None, 30):
        fake = _FakeOpenAI()
        kwargs = {} if lead is None else {"lead_min": lead}
        await ai.generate_meeting_prep_nudge(openai=fake, http=None, repo=_FakeRepo([]), user_id="u", schedule=MEETING, **kwargs)
        prompts[lead] = fake.chat.completions.calls[0]["messages"][0]["content"]
    # 기본(인자 없음)은 시점을 15분으로 고정하던 때와 같은 문장
    assert "미팅 15분 전 휴대폰 알림" in prompts[None] and "미팅 전 15분 안에" in prompts[None]
    # 30분 전으로 바꾼 사용자에게는 두 곳 모두 30분 — 자리표시자·15분이 남지 않는다
    assert "미팅 30분 전 휴대폰 알림" in prompts[30] and "미팅 전 30분 안에" in prompts[30]
    assert "{LEAD}" not in prompts[30] and "15분" not in prompts[30]
