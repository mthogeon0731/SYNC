"""Ghost Distillation 델타 병합·인물 기억·gpt-6 파라미터 정규화 테스트.

OpenAI/Supabase 대신 호출을 기록하는 가짜 객체를 사용한다(네트워크 없음).
"""
import json
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import ai
from app.services.context import find_person, people_context, person_key, split_people


class _Completions:
    def __init__(self, content):
        self.content = content
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        message = type("Message", (), {"content": self.content})()
        choice = type("Choice", (), {"message": message})()
        return type("Response", (), {"choices": [choice]})()


class _FakeOpenAI:
    def __init__(self, content="{}"):
        self.chat = type("Chat", (), {})()
        self.chat.completions = _Completions(content)


class _FakeRepo:
    """get_user_ltm은 준비된 응답을 순서대로 반환(마지막 값 유지) — 증류 중 다른 쓰기를 재현."""

    def __init__(self, ltm_reads, glossary=None):
        self.ltm_reads = list(ltm_reads)
        self.glossary = glossary or []
        self.saved = []
        self.terms = []

    async def get_user_ltm(self, *, user_id):
        item = self.ltm_reads.pop(0) if len(self.ltm_reads) > 1 else self.ltm_reads[0]
        if isinstance(item, Exception):
            raise item
        return item

    async def get_user_glossary(self, *, user_id):
        return self.glossary

    async def upsert_user_ltm(self, *, user_id, memory_json):
        self.saved.append(memory_json)

    async def upsert_glossary_terms(self, *, user_id, terms):
        self.terms.extend(terms)


def test_person_key_and_split_people():
    assert person_key("김 대표님") == person_key("김대표") == "김대표"
    assert person_key("나 홀로") == "" and person_key("혼자") == ""
    assert split_people("김대표, 이팀장 / Alex") == ["김대표", "이팀장", "Alex"]
    assert split_people("나 홀로") == [] and split_people(None) == []


def test_merge_keeps_existing_memory_dedupes_and_caps():
    current = {"insights": [{"a": 1}], "patterns": {"peak_time": "Evening"}}
    delta = ai._DistillResult(new_insights=[{"a": 1}, {"b": 2}], pattern_updates={"peak_time": "Morning"})
    merged = ai._merge_ltm(current, delta, {})
    assert merged["insights"] == [{"a": 1}, {"b": 2}]
    assert merged["patterns"] == {"peak_time": "Morning"}
    assert current == {"insights": [{"a": 1}], "patterns": {"peak_time": "Evening"}}  # 원본 불변

    many = ai._DistillResult(new_insights=[{"i": n} for n in range(60)])
    assert len(ai._merge_ltm({}, many, {})["insights"]) == ai._LTM_MAX_INSIGHTS
    broken = {"insights": "broken", "patterns": [], "people": None}
    assert ai._merge_ltm(broken, ai._DistillResult(), {}) == {"insights": [], "patterns": {}, "people": {}}


def test_merge_people_normalizes_names_and_keeps_latest_date():
    current = {"people": {"김대표": {"name": "김대표", "facts": ["시리즈A 직후"], "last_date": "2026-10-01"}}}
    delta = ai._DistillResult.model_validate({"people_updates": [
        {"name": "김 대표님", "org": "X사", "role": None, "facts": ["시리즈A 직후", "B2B 피벗"], "topics": None},
    ]})
    merged = ai._merge_ltm(current, delta, {"김대표": "2026-11-03", "나 홀로": "2026-11-03"})
    person = merged["people"]["김대표"]
    assert list(merged["people"]) == ["김대표"]
    assert person["org"] == "X사" and "role" not in person
    assert person["facts"] == ["시리즈A 직후", "B2B 피벗"] and person["last_date"] == "2026-11-03"
    older = ai._merge_ltm(merged, ai._DistillResult(), {"김대표": "2026-01-01"})
    assert older["people"]["김대표"]["last_date"] == "2026-11-03"


def test_merge_people_joins_company_prefixed_name_and_keeps_namesake_apart():
    current = {"people": {"정하윤심사역": {"name": "정하윤 심사역", "org": "노바브릿지벤처스",
                                       "facts": ["후속: 월별 리텐션 데이터 전달"], "last_date": "2026-10-28"}}}
    delta = ai._DistillResult.model_validate({"people_updates": [
        {"name": "정하윤 심사역", "org": "노바브릿지벤처스", "facts": ["리텐션 데이터 전달 완료 11/8"]},
        {"name": "정하윤 심사역", "org": "알파벤처스", "facts": ["알파 IR 피드백"]},  # 동명 다른 회사
    ]})
    met = {"노바브릿지벤처스 정하윤 심사역": "2026-11-08", "알파벤처스 정하윤 심사역": "2026-11-07"}
    people = ai._merge_ltm(current, delta, met)["people"]

    assert set(people) == {"정하윤심사역", "알파벤처스정하윤심사역"}  # 같은 사람은 한 항목, 동명 다른 회사는 따로
    nova, alpha = people["정하윤심사역"], people["알파벤처스정하윤심사역"]
    assert nova["facts"] == ["후속: 월별 리텐션 데이터 전달", "리텐션 데이터 전달 완료 11/8"]
    assert nova["org"] == "노바브릿지벤처스" and nova["last_date"] == "2026-11-08"
    assert alpha == {"name": "알파벤처스 정하윤 심사역", "last_date": "2026-11-07", "org": "알파벤처스", "facts": ["알파 IR 피드백"]}


def test_merge_drops_resolved_followup_only_on_exact_match():
    # 끝난 후속은 증류 델타가 원문 그대로 돌려줄 때만 지운다 — 글자가 다르거나 "후속:"이 아니면 아무것도 지우지 않음
    filler = [f"배경 {n}" for n in range(6)]
    current = {"people": {
        "최지훈md": {"name": "최지훈 MD", "org": "그린마켓",
                    "facts": [*filler, "후속: 단가표 11/6까지 전달", "후속: 물류비 11/10까지 회신"]},
        "박상철공장장": {"name": "박상철 공장장", "facts": ["후속: 단가표 11/6까지 전달"]},
        "오세영실장": {"name": "오세영 실장", "facts": ["후속: 감액안 받기"]},
    }}
    delta = ai._DistillResult.model_validate({"people_updates": [
        {"name": "최지훈 MD", "org": "그린마켓", "facts": ["단가표 전달 완료 11/4"],
         "resolved": ["후속: 단가표 11/6까지 전달", "후속: 물류비 11/10 까지 회신", "배경 0"]},
        {"name": "오세영 실장", "resolved": ["후속: 감액안 받기"]},
        {"name": "박상철 공장장", "resolved": None},
    ]})
    people = ai._merge_ltm(current, delta, {})["people"]

    # 상한 8개 — 지운 자리에 완료 사실이 들어가 맨 앞 "배경 0"이 밀려나지 않는다
    assert people["최지훈md"]["facts"] == [*filler, "후속: 물류비 11/10까지 회신", "단가표 전달 완료 11/4"]
    assert people["박상철공장장"]["facts"] == ["후속: 단가표 11/6까지 전달"]  # 다른 사람의 같은 후속은 남음
    assert people["오세영실장"]["facts"] == []  # 하나뿐이던 후속을 지우면 빈 목록


async def test_create_completion_strips_temperature_only_when_reasoning():
    fake = _FakeOpenAI("ok")
    for effort in ("none", "low", ""):
        await ai._create_completion(fake, reasoning_effort=effort, model="m", messages=[], temperature=0.1)
    none_call, low_call, legacy_call = fake.chat.completions.calls
    assert none_call["reasoning_effort"] == "none" and none_call["temperature"] == 0.1
    assert low_call["reasoning_effort"] == "low" and "temperature" not in low_call
    assert "reasoning_effort" not in legacy_call and legacy_call["temperature"] == 0.1

    assert await ai._create_completion(_FakeOpenAI(None), reasoning_effort="", model="m", messages=[]) == ""


async def test_distill_merges_delta_into_freshly_read_ltm():
    delta = {
        "new_insights": [{"cat": "업무", "score": "H"}],
        "pattern_updates": None,
        "people_updates": [{"name": "김대표님", "org": "X사", "facts": ["시리즈A 직후"]}],
        "new_glossary_terms": [{"category": "ent", "code": "E_KIM", "meaning": "김대표"}],
    }
    first = {"insights": [{"old": 1}]}
    latest = {"insights": [{"old": 1}], "people": {"이팀장": {"name": "이팀장"}}}  # AI 호출 중 다른 증류가 저장
    repo = _FakeRepo([first, latest])
    fake = _FakeOpenAI(json.dumps(delta, ensure_ascii=False))
    schedule = {"date": "2026-11-05", "title": "투자 미팅", "with_who": "김대표",
                "insight": "AI가 만든 넛지", "user_id": "u", "dest_lat": 37.5}

    await ai.distill_and_update_ltm(fake, repo, "u", schedule)

    saved = repo.saved[-1]
    assert set(saved["people"]) == {"이팀장", "김대표"}
    assert saved["people"]["김대표"]["org"] == "X사"
    assert saved["people"]["김대표"]["last_date"] == "2026-11-05"
    assert saved["insights"] == [{"old": 1}, {"cat": "업무", "score": "H"}]
    assert repo.terms == [{"category": "ent", "code": "E_KIM", "meaning": "김대표"}]
    prompt = fake.chat.completions.calls[0]["messages"][1]["content"]
    assert "AI가 만든 넛지" not in prompt and "dest_lat" not in prompt


async def test_distill_does_not_overwrite_when_latest_read_fails():
    repo = _FakeRepo([{"insights": [{"keep": 1}]}, RuntimeError("db down")])
    fake = _FakeOpenAI(json.dumps({"new_insights": [{"n": 1}]}))
    await ai.distill_and_update_ltm(fake, repo, "u", {"title": "x", "date": "2026-11-05"})
    assert repo.saved == []


async def test_single_distill_drops_followup_only_after_rating_or_retro():
    # 예정 일정 등록·별점 전 메모 수정은 후속을 지우지 않는다 — 모델이 "회신본 지참"을 완료로 읽어 resolved에 넣어도
    ltm = {"people": {"최지훈md": {"name": "최지훈 MD", "org": "그린마켓", "facts": ["후속: 회신 11/10까지"]}}}
    delta = json.dumps({"people_updates": [{"name": "최지훈 MD", "org": "그린마켓", "resolved": ["후속: 회신 11/10까지"]}]},
                       ensure_ascii=False)
    planned = {"date": "2026-11-11", "title": "3차 미팅", "with_who": "최지훈 MD", "memo": "회신본 지참"}
    for row, left in ((planned, ["후속: 회신 11/10까지"]), ({**planned, "rating": 4, "rating_note": "회신 전달함"}, [])):
        repo = _FakeRepo([ltm])
        await ai.distill_and_update_ltm(_FakeOpenAI(delta), repo, "u", row)
        assert repo.saved[-1]["people"]["최지훈md"]["facts"] == left


async def test_nightly_batch_feeds_people_fields_and_registers_person():
    repo = _FakeRepo([{}])
    fake = _FakeOpenAI("{}")
    await ai.distill_daily_batch(
        openai=fake, repo=repo, user_id="u", date="2026-11-04", deltas=[],
        schedules=[{"title": "IR 미팅", "with_who": "김대표", "memo": "후속 자료 요청", "rating": 4, "date": "2026-11-04"}],
    )
    prompt = fake.chat.completions.calls[0]["messages"][1]["content"]
    assert "김대표" in prompt and "후속 자료 요청" in prompt
    assert repo.saved[-1]["people"]["김대표"]["last_date"] == "2026-11-04"


async def test_distill_input_dates_retro_relative_dates_but_not_memo():
    # 회고 속 상대 날짜는 기록 날짜에서 센 M/D와 함께 넘긴다 — facts가 기준일 없는 "다음 주 화요일까지"를 저장하지 않게
    row = {"title": "그린마켓 2차 단가 협상", "with_who": "최지훈 MD", "date": "2026-11-06", "rating": 3,
           "memo": "금요일 전까지 샘플 준비", "rating_note": "다음 주 화요일까지 회신하기로 함"}
    fake = _FakeOpenAI("{}")
    await ai.distill_and_update_ltm(fake, _FakeRepo([{}]), "u", row)
    await ai.distill_daily_batch(openai=fake, repo=_FakeRepo([{}]), user_id="u", date="2026-11-06", schedules=[row], deltas=[])

    assert len(fake.chat.completions.calls) == 2  # 단건·야간 두 경로
    for call in fake.chat.completions.calls:
        prompt = call["messages"][1]["content"]
        assert "다음 주 화요일(11/10)까지 회신하기로 함" in prompt
        assert "금요일 전까지 샘플 준비" in prompt  # 메모는 쓴 날을 몰라 그대로


def test_nudge_time_rounding_and_solo_schedules():
    from app.core.scheduler import _is_productive_activity, _split_hour

    assert _split_hour(10 + 10 / 60) == (10, 10)  # int 절삭이면 (10, 9)
    assert _split_hour(23.5) == (23, 30)
    assert _is_productive_activity({"with_who": "김대표", "category": "업무"}) is True
    assert _is_productive_activity({"with_who": "나 홀로", "category": "업무"}) is False


def test_people_context_includes_only_requested_people():
    ltm = {"people": {"김대표": {"name": "김대표", "org": "X사", "facts": ["시리즈A 직후"]},
                      "박이사": {"name": "박이사"}}}
    text = people_context(ltm, ["김 대표님"])
    assert "김대표 (X사)" in text and "시리즈A 직후" in text and "박이사" not in text
    assert people_context({}, ["김대표"]) == ""


# 대표님 계정 데모 데이터와 같은 모양: 증류가 org를 채운 인물 + 이름 없이 호칭만 남은 기억
PEOPLE = {
    "정하윤심사역": {"name": "정하윤 심사역", "org": "노바브릿지벤처스", "facts": ["후속: 월별 리텐션 데이터 전달"]},
    "심사역": {"name": "심사역", "role": "심사역"},
    "노바브릿지벤처스이도윤이사": {"name": "노바브릿지벤처스 이도윤 이사", "org": "노바브릿지벤처스"},  # 키에 회사명이 든 예전 표기
}


def test_find_person_ignores_company_prefix_only_when_org_matches():
    assert find_person(PEOPLE, "노바브릿지벤처스 정하윤 심사역") == "정하윤심사역"
    assert find_person(PEOPLE, "정하윤 심사역님") == "정하윤심사역"
    assert find_person(PEOPLE, "이도윤 이사") == "노바브릿지벤처스이도윤이사"  # 반대 방향
    assert find_person(PEOPLE, "알파벤처스 정하윤 심사역") is None             # 동명 다른 회사
    assert find_person(PEOPLE, "알파벤처스 김민수 심사역") is None             # 호칭만 같은 다른 사람
    assert find_person(PEOPLE, "심사역") == "심사역"
    assert find_person(PEOPLE, "노바브릿지벤처스") is None                     # 회사명만
    assert find_person(PEOPLE, "혼자") is None and find_person(None, "정하윤 심사역") is None

    ltm = {"people": PEOPLE}
    assert "후속: 월별 리텐션 데이터 전달" in people_context(ltm, ["노바브릿지벤처스 정하윤 심사역"])
    assert people_context(ltm, ["알파벤처스 정하윤 심사역", "알파벤처스 김민수 심사역"]) == ""
