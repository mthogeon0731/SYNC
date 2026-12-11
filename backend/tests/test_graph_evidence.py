"""지식 그래프 근거 층 테스트 — repository RPC 래퍼(사용자 범위 고정)부터 투영·근거 텍스트·프롬프트 주입까지 (네트워크 없음)."""
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import BackgroundTasks

from app.db.repository import ScheduleRepository
from app.models.schemas import ScheduleUpdateRequest
from app.routers import graph as graph_api
from app.routers import schedules
from app.services import ai, graph
from app.utils.time import classify_time_block


class _FakeClient:
    """table().insert()·rpc() 호출을 기록하고 준비된 data를 돌려주는 가짜 Supabase 클라이언트."""

    def __init__(self, data=None):
        self.data = data
        self.calls = []

    def table(self, name):
        return self

    def insert(self, record):
        self.calls.append(("insert", record))
        return self

    def rpc(self, fn, params):
        self.calls.append((fn, params))
        return self

    def select(self, columns):
        return self

    def eq(self, column, value):
        self.calls.append(("eq", (column, value)))
        return self

    def order(self, column, **kwargs):
        return self

    def range(self, start, end):
        self.calls.append(("range", (start, end)))
        return self

    async def execute(self):
        data = self.data
        ranges = [args for name, args in self.calls if name == "range"]
        if isinstance(data, list) and ranges:  # range 페이지 조회 흉내 — 마지막 range 구간만 돌려준다
            start, end = ranges[-1]
            data = data[start:end + 1]
        return type("Res", (), {"data": data})()


async def test_insert_returns_saved_row_for_graph_projection():
    saved = {"id": "s1", "user_id": "u", "title": "IR 미팅"}
    assert await ScheduleRepository(_FakeClient([saved])).insert({"user_id": "u", "title": "IR 미팅"}) == saved
    assert await ScheduleRepository(_FakeClient([])).insert({"user_id": "u"}) == {}


async def test_graph_rpcs_are_scoped_to_user_and_skip_empty_input():
    client = _FakeClient([{"key": "김대표"}])
    repo = ScheduleRepository(client)

    rows = await repo.get_connected_insights(
        user_id="u", node_type="person", keys=["김대표"], until="2026-11-05", exclude_id="m1",
    )
    assert rows == [{"key": "김대표"}]
    assert client.calls[-1] == ("get_connected_insights", {
        "p_user_id": "u", "p_node_type": "person", "p_keys": ["김대표"], "p_until": "2026-11-05", "p_exclude": "m1",
    })
    await repo.get_slot_evidence(user_id="u", categories=["업무"])
    assert client.calls[-1] == ("get_slot_evidence", {"p_user_id": "u", "p_categories": ["업무"]})
    client.data = 2
    assert await repo.project_graph_events(user_id="u", events=[{"schedule_id": "s1"}, {"schedule_id": "s2"}]) == 2
    assert client.calls[-1][0] == "graph_project_events" and client.calls[-1][1]["p_user_id"] == "u"

    before = len(client.calls)
    assert await repo.project_graph_events(user_id="u", events=[]) == 0
    assert await repo.get_connected_insights(user_id="u", node_type="person", keys=[]) == []
    assert await repo.get_slot_evidence(user_id="u", categories=[]) == []
    assert len(client.calls) == before  # 빈 입력은 RPC를 부르지 않는다


class _GraphRepo:
    """그래프 RPC 래퍼와 LTM 읽기를 흉내 — 투영 요청·조회 인자를 기록하고 준비된 집계·LTM을 돌려준다."""

    def __init__(self, slot_rows=(), person_rows=(), fail=False, ltm=None):
        self.slot_rows, self.person_rows, self.fail, self.ltm = list(slot_rows), list(person_rows), fail, ltm
        self.projected, self.queries = [], []

    def _check(self):
        if self.fail:
            raise RuntimeError("db down")

    async def get_user_ltm(self, *, user_id):  # 투영이 인물 키를 정하려고 읽는다 (Exception이면 읽기 실패)
        self._check()
        if isinstance(self.ltm, Exception):
            raise self.ltm
        return self.ltm or {}

    async def project_graph_events(self, *, user_id, events):
        self._check()
        self.projected.append((user_id, events))
        return len(events)

    async def get_slot_evidence(self, *, user_id, categories):
        self._check()
        self.queries.append(("slot", user_id, categories))
        return self.slot_rows

    async def get_connected_insights(self, *, user_id, node_type, keys, until=None, exclude_id=None):
        self._check()
        self.queries.append(("person", user_id, keys, until, exclude_id))
        return self.person_rows


def test_schedule_links_normalize_people_place_category_and_slot():
    links = graph.schedule_links(
        {"with_who": "김 대표님, 김대표 / 나", "location": " 스타벅스 강남역 ", "category": "업무", "hour": 9.5}
    )
    assert [(x["type"], x["key"], x["relation"]) for x in links] == [
        ("person", "김대표", "WITH"), ("place", "스타벅스강남역", "AT"),
        ("category", "업무", "IN"), ("timeslot", "Morning", "DURING"),
    ]
    assert links[1]["label"] == "스타벅스 강남역"
    assert graph.schedule_links({"with_who": "혼자", "location": "", "category": "", "hour": None}) == []
    assert [classify_time_block(h) for h in (5.9, 6.0, 12.0, 17.0, 21.0, 23.5)] == [
        "Night", "Morning", "Afternoon", "Evening", "Night", "Night",
    ]


async def test_project_schedules_sends_links_skips_rows_without_id_and_swallows_errors():
    repo = _GraphRepo()
    await graph.project_schedules(repo, "u", [{"id": "s1", "title": "IR", "with_who": "김대표", "hour": 14.0}, {"title": "id 없음"}])
    [(user_id, events)] = repo.projected
    assert user_id == "u" and [e["schedule_id"] for e in events] == ["s1"]
    assert {(x["type"], x["key"]) for x in events[0]["links"]} == {("person", "김대표"), ("timeslot", "Afternoon")}

    await graph.project_schedules(repo, "u", [{"title": "id 없음"}])
    assert len(repo.projected) == 1  # 투영할 일정이 없으면 RPC를 부르지 않는다
    await graph.project_schedules(_GraphRepo(fail=True), "u", [{"id": "s1"}])  # DB 오류는 삼킨다


async def test_evidence_text_copies_db_aggregates_and_is_empty_without_records():
    repo = _GraphRepo(
        slot_rows=[
            {"category": "학업", "timeslot": "Evening", "rated": 2, "avg_rating": 2.0},
            {"category": "학업", "timeslot": "Morning", "rated": 4, "avg_rating": 4.5},
        ],
        person_rows=[
            {"key": "이팀장", "label": "이팀장", "events": 1, "rated": 0, "avg_rating": None, "last_date": "2026-10-29"},
            {"key": "김대표", "label": "김대표", "events": 4, "rated": 3, "avg_rating": 3.3, "last_date": "2026-10-21"},
        ],
    )
    slot = await graph.fetch_slot_evidence(repo, "u", ["학업", "학업", ""])
    assert slot.splitlines()[1:] == [
        "- 학업 × 오전(06~12시): 별점 4건 평균 4.5점",
        "- 학업 × 저녁(17~21시): 별점 2건 평균 2.0점",
    ]
    assert repo.queries[-1] == ("slot", "u", ["학업"])

    person = await graph.fetch_person_evidence(repo, "u", ["김 대표님", "이팀장"], until_date="2026-11-05", exclude_id="m1")
    assert person.splitlines()[1:] == [  # with_who 순서, 이름은 일정에 적힌 그대로
        "- 김 대표님: 이번이 5번째 만남 · 지난 4건 중 별점 3건 평균 3.3점 · 마지막 2026-10-21",
        "- 이팀장: 이번이 2번째 만남 · 지난 1건, 별점 기록 없음 · 마지막 2026-10-29",
    ]
    assert repo.queries[-1] == ("person", "u", ["김대표", "이팀장"], "2026-11-05", "m1")

    for empty in (_GraphRepo(), _GraphRepo(fail=True)):  # 기록이 없거나 DB 오류면 섹션 자체를 만들지 않는다
        assert await graph.fetch_slot_evidence(empty, "u", ["업무"]) == ""
        assert await graph.fetch_person_evidence(empty, "u", ["김대표"], until_date="2026-11-05") == ""


# 대표님 계정 LTM과 같은 모양 — 소속(org)이 저장된 인물 + 호칭만 있는 기억
_PEOPLE = {
    "심사역": {"name": "심사역"},
    "정하윤심사역": {"name": "정하윤 심사역", "org": "노바브릿지벤처스"},
}


def test_company_prefixed_companion_joins_ltm_person_node_and_namesakes_stay_apart():
    def person(with_who, people=_PEOPLE):
        [link] = [x for x in graph.schedule_links({"with_who": with_who}, people) if x["type"] == "person"]
        return link["key"], link["label"]

    # 회사명을 붙여 적어도 기억 속 그 사람의 노드에 붙고, 노드 이름은 기억 속 이름으로 고정된다
    assert person("노바브릿지벤처스 정하윤 심사역") == person("정하윤 심사역") == ("정하윤심사역", "정하윤 심사역")
    # 동명 다른 회사 사람, 호칭만 같은 다른 사람은 따로 남는다
    assert person("알파벤처스 정하윤 심사역") == ("알파벤처스정하윤심사역", "알파벤처스 정하윤 심사역")
    assert person("노바브릿지벤처스 김민수 심사역") == ("노바브릿지벤처스김민수심사역", "노바브릿지벤처스 김민수 심사역")
    # 기억이 없으면 지금처럼 적힌 표기 그대로
    assert person("노바브릿지벤처스 정하윤 심사역", None) == ("노바브릿지벤처스정하윤심사역", "노바브릿지벤처스 정하윤 심사역")


async def test_projection_and_person_evidence_use_ltm_person_keys():
    meeting = {"id": "m2", "title": "2차 미팅", "with_who": "노바브릿지벤처스 정하윤 심사역"}
    repo = _GraphRepo(ltm={"people": _PEOPLE})
    await graph.project_schedules(repo, "u", [meeting])
    [(_, [event])] = repo.projected
    assert [(x["key"], x["label"]) for x in event["links"]] == [("정하윤심사역", "정하윤 심사역")]

    failing = _GraphRepo(ltm=RuntimeError("ltm down"))
    await graph.project_schedules(failing, "u", [meeting])
    assert failing.projected == []  # LTM을 못 읽으면 표기 그대로 투영해 노드를 가르지 않고 건너뛴다

    repo = _GraphRepo(person_rows=[
        {"key": "정하윤심사역", "label": "정하윤 심사역", "events": 1, "rated": 1, "avg_rating": 3.0, "last_date": "2026-10-28"},
    ])
    text = await graph.fetch_person_evidence(
        repo, "u", ["노바브릿지벤처스 정하윤 심사역"], until_date="2026-11-08", exclude_id="m2", people=_PEOPLE,
    )
    assert repo.queries[-1] == ("person", "u", ["정하윤심사역"], "2026-11-08", "m2")
    assert text.splitlines()[1:] == [  # 조회는 기억 속 키로, 이름은 일정에 적힌 그대로
        "- 노바브릿지벤처스 정하윤 심사역: 이번이 2번째 만남 · 지난 1건 중 별점 1건 평균 3.0점 · 마지막 2026-10-28",
    ]


class _DistillRepo(_GraphRepo):
    """증류 경로용 — LTM(기본 빈 값, _GraphRepo)·약어 사전은 비어 있고 저장은 버린다."""

    async def get_user_glossary(self, *, user_id):
        return []

    async def upsert_user_ltm(self, *, user_id, memory_json):
        pass

    async def upsert_glossary_terms(self, *, user_id, terms):
        pass


class _OpenAI:
    """호출을 기록하는 가짜 OpenAI — chat.completions.create가 항상 content를 돌려준다."""

    def __init__(self, content="{}"):
        self.content, self.calls = content, []
        self.chat = type("Chat", (), {"completions": self})()

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        message = type("Message", (), {"content": self.content})()
        return type("Response", (), {"choices": [type("Choice", (), {"message": message})()]})()


async def test_distillation_projects_schedules_into_graph():
    repo = _DistillRepo()
    await ai.distill_and_update_ltm(_OpenAI(), repo, "u", {"id": "s1", "title": "IR", "with_who": "김대표", "hour": 10.0})
    await ai.distill_daily_batch(
        openai=_OpenAI(), repo=repo, user_id="u", date="2026-11-07", deltas=[],
        schedules=[{"id": "s2", "title": "스터디", "category": "학업", "hour": 19.0}],
    )
    assert [[e["schedule_id"] for e in events] for _, events in repo.projected] == [["s1"], ["s2"]]


async def test_update_reprojects_without_llm_when_only_graph_fields_change():
    class _Repo:
        async def update(self, *, user_id, schedule_id, data):
            return 1

    async def queued(**fields):
        tasks = BackgroundTasks()
        await schedules.update_schedule(
            schedule_id="s1", req=ScheduleUpdateRequest(**fields), repo=_Repo(), user_id="u", background_tasks=tasks,
        )
        return [t.kwargs["distill"] for t in tasks.tasks]

    assert await queued(hour=15) == [False]       # 시간만 → LLM 없이 투영만
    assert await queued(location="") == [False]   # 장소를 지워도 연결이 바뀐다
    assert await queued(rating=4) == [True]       # 별점 → 재증류(투영 포함)
    assert await queued(title="새 제목") == []     # 제목만 → 백그라운드 작업 없음


class _PromptRepo(_DistillRepo):
    """프롬프트 조립 경로용 — 단기 기억·과거 만남·당일 일정은 비어 있다."""

    async def recent_history(self, **kwargs):
        return []

    async def get_recent_meetings_with(self, **kwargs):
        return []

    async def list_by_date(self, *, user_id, date):
        return []


async def test_ghost_and_meeting_prompts_carry_evidence_only_when_recorded(monkeypatch):
    async def _no_search(http, name):
        return "검색 결과 없음"

    monkeypatch.setattr(ai, "fetch_person_info", _no_search)

    async def ghost_prompt(repo):
        fake = _OpenAI('{"suggestions": []}')
        await ai.generate_schedule_suggestions(
            openai=fake, repo=repo, user_id="u", target_date="2026-11-08", todays_schedules=[],
            unfinished=[{"id": "g1", "title": "논문 읽기", "category": "학업", "duration": 1.0}],
        )
        return fake.calls[0]["messages"][1]["content"]

    meeting = {"id": "m1", "title": "정수민 대표 미팅", "with_who": "정수민 대표",
               "date": "2026-11-08", "hour": 15.0, "duration": 1.0, "category": "업무"}

    async def meeting_prompt(repo):
        fake = _OpenAI("ok")
        await ai.generate_meeting_prep_nudge(openai=fake, http=None, repo=repo, user_id="u", schedule=meeting)
        return fake.calls[0]["messages"][1]["content"]

    repo = _PromptRepo(slot_rows=[{"category": "학업", "timeslot": "Morning", "rated": 4, "avg_rating": 4.5}])
    assert "- 학업 × 오전(06~12시): 별점 4건 평균 4.5점" in await ghost_prompt(repo)
    assert repo.queries[-1] == ("slot", "u", ["학업"])

    repo = _PromptRepo(person_rows=[
        {"key": "정수민대표", "label": "정수민 대표", "events": 2, "rated": 1, "avg_rating": 3.0, "last_date": "2026-10-30"},
    ])
    assert "- 정수민 대표: 이번이 3번째 만남 · 지난 2건 중 별점 1건 평균 3.0점 · 마지막 2026-10-30" in await meeting_prompt(repo)
    assert repo.queries[-1] == ("person", "u", ["정수민대표"], "2026-11-08", "m1")

    # 근거가 없으면 섹션을 넣지 않는다 (없는 숫자를 만들 입력을 주지 않음)
    assert "[근거" not in await ghost_prompt(_PromptRepo())
    assert "[근거" not in await meeting_prompt(_PromptRepo())


async def test_meeting_prep_evidence_counts_company_prefixed_companion_as_remembered_person(monkeypatch):
    async def _no_search(http, name):
        return "검색 결과 없음"

    monkeypatch.setattr(ai, "fetch_person_info", _no_search)
    repo = _PromptRepo(ltm={"people": _PEOPLE}, person_rows=[
        {"key": "정하윤심사역", "label": "정하윤 심사역", "events": 1, "rated": 1, "avg_rating": 3.0, "last_date": "2026-10-28"},
    ])
    fake = _OpenAI("ok")
    meeting = {"id": "m2", "title": "노바브릿지벤처스 정하윤 심사역 2차 미팅", "with_who": "노바브릿지벤처스 정하윤 심사역",
               "date": "2026-11-08", "hour": 14.0, "duration": 1.0, "category": "업무"}
    await ai.generate_meeting_prep_nudge(openai=fake, http=None, repo=repo, user_id="u", schedule=meeting)

    assert repo.queries[-1] == ("person", "u", ["정하윤심사역"], "2026-11-08", "m2")  # 그래프 노드와 같은 키로 센다
    assert ("- 노바브릿지벤처스 정하윤 심사역: 이번이 2번째 만남 · 지난 1건 중 별점 1건 평균 3.0점 · 마지막 2026-10-28"
            in fake.calls[0]["messages"][1]["content"])


def _edge(event_id, rating, date, node_id, node_type, key):
    """get_graph_rows 한 행 — 일정(event)과 개체(entity) 노드, 일정의 별점·날짜."""
    return {
        "relation": "X",
        "event": {"id": event_id, "schedule": {"rating": rating, "date": date}},
        "entity": {"id": node_id, "node_type": node_type, "key": key, "label": key},
    }


async def test_graph_api_aggregates_nodes_and_cross_type_links_for_the_user_only():
    rows = [
        _edge(1, 4.0, "2026-10-01", 10, "person", "김대표"), _edge(1, 4.0, "2026-10-01", 20, "category", "업무"),
        _edge(2, 2.5, "2026-10-15", 10, "person", "김대표"), _edge(2, 2.5, "2026-10-15", 11, "person", "이팀장"),
        _edge(2, 2.5, "2026-10-15", 20, "category", "업무"),
        _edge(3, None, "2026-10-20", 11, "person", "이팀장"), _edge(3, None, "2026-10-20", 21, "category", "학업"),
    ]
    client = _FakeClient(rows)
    result = await graph_api.get_graph(repo=ScheduleRepository(client), user_id="u")

    assert ("eq", ("event.user_id", "u")) in client.calls  # 본인 그래프만 — event 노드의 user_id로 거른다
    assert result["summary"] == {"events": 3, "rated": 2, "first_date": "2026-10-01", "last_date": "2026-10-20"}
    nodes = {n["key"]: n for n in result["nodes"]}
    assert nodes["김대표"] == {  # (4 + 2.5) / 2 = 3.25 → 3.3 (SQL round와 같은 사사오입)
        "id": 10, "type": "person", "key": "김대표", "label": "김대표",
        "events": 2, "rated": 2, "avg_rating": 3.3, "last_date": "2026-10-15",
    }
    assert nodes["학업"]["rated"] == 0 and nodes["학업"]["avg_rating"] is None
    links = {(x["source"], x["target"]): x for x in result["links"]}
    assert (10, 11) not in links  # 같은 유형(사람끼리)은 잇지 않는다
    assert links[(10, 20)]["events"] == 2 and links[(10, 20)]["avg_rating"] == 3.3
    assert links[(11, 21)] == {"source": 11, "target": 21, "events": 1, "rated": 0, "avg_rating": None, "last_date": "2026-10-20"}

    empty = await graph_api.get_graph(repo=ScheduleRepository(_FakeClient([])), user_id="u")
    assert empty == {"summary": {"events": 0, "rated": 0, "first_date": None, "last_date": None}, "nodes": [], "links": []}

    # 첫 기록부터 전부 — PostgREST 1회 상한(1000행)에 잘리지 않게 끝까지 페이지 조회한다
    paged = _FakeClient(rows)
    assert await ScheduleRepository(paged).get_graph_rows(user_id="u", page=3) == rows
    assert [args for name, args in paged.calls if name == "range"] == [(0, 2), (3, 5), (6, 8)]
