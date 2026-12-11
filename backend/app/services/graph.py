"""지식 그래프 근거 층 — 일정을 사건·인물·장소·카테고리·시간대 노드로 투영하고, 건수·평균 별점을 프롬프트 [근거] 텍스트로 만든다.

- schedule_links       : 일정 한 건 → 연결할 개체 노드 (LLM 없이 이미 파싱된 필드만, 정규화 키 — 인물은 LTM 기억 기준 find_person)
- project_schedules    : 일정들을 그래프에 투영 (멱등, 실패는 로깅만 — 증류·응답을 막지 않음)
- fetch_slot_evidence  : 카테고리 × 시간대 별점 집계 → Ghost Block [근거]
- fetch_person_evidence: 상대 인물별 지난 일정 건수·별점 → 미팅 준비 [근거]
- build_graph          : Graph 탭 원자료 → 노드 통계 + 유형이 다른 개체 쌍의 동시 출현 집계

건수·평균은 DB가 schedules 원본에서 세고(supabase/migrations/*_graph_evidence_layer.sql),
이 모듈은 그 값을 그대로 옮겨 적기만 한다. 모델에게 산술을 맡기지 않는다.
"""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from itertools import combinations

from app.db.repository import ScheduleRepository
from app.services.context import find_person, person_key, split_people
from app.utils.time import classify_time_block

logger = logging.getLogger(__name__)

SLOT_LABELS = {
    "Morning":   "오전(06~12시)",
    "Afternoon": "오후(12~17시)",
    "Evening":   "저녁(17~21시)",
    "Night":     "밤(21~06시)",
}
_EVIDENCE_HEADER = "[근거 — 코드가 센 기록 집계. 건수·평균은 이 값을 그대로 쓰세요]"


def schedule_links(schedule: dict, people: dict | None = None) -> list[dict]:
    """일정 한 건 → 연결할 개체 노드 [{type, key, label, relation}]. 같은 (type, key)는 하나로 합친다.

    people(LTM 인물 기억)에 있는 사람은 그 기억의 키·이름으로 잇는다(같은 사람 판정은 find_person).
    '노바브릿지벤처스 정하윤 심사역'도 org가 노바브릿지벤처스인 '정하윤심사역' 노드에 붙는다. 기억에 없으면 적힌 표기 그대로.
    """
    links = []
    for name in split_people(schedule.get("with_who")):
        key = find_person(people, name)
        label = (people[key].get("name") if key else None) or name  # 노드 이름이 마지막에 투영된 일정의 표기로 바뀌지 않게
        links.append({"type": "person", "key": key or person_key(name), "label": label, "relation": "WITH"})
    place = (schedule.get("location") or "").strip()
    if place:
        links.append({"type": "place", "key": re.sub(r"\s+", "", place).lower(), "label": place, "relation": "AT"})
    category = (schedule.get("category") or "").strip()
    if category:
        links.append({"type": "category", "key": category, "label": category, "relation": "IN"})
    hour = schedule.get("hour")
    if isinstance(hour, (int, float)):
        slot = classify_time_block(float(hour))
        links.append({"type": "timeslot", "key": slot, "label": SLOT_LABELS[slot], "relation": "DURING"})
    return list({(link["type"], link["key"]): link for link in links}.values())


async def project_schedules(repo: ScheduleRepository, user_id: str, schedules: list[dict]) -> None:
    """일정들을 그래프에 투영한다. 같은 일정을 다시 투영하면 그 일정의 엣지를 교체한다(멱등).

    인물 키는 LTM 인물 기억 기준(find_person)이라, 투영할 일정이 있을 때만 LTM을 한 번 읽는다.
    id가 없는 일정은 건너뛴다. BackgroundTask·야간 배치에서 부르므로 실패는 로깅만 하고 삼킨다.
    LTM을 못 읽으면 투영하지 않는다 — 표기 그대로 투영하면 같은 사람이 다른 노드로 갈린다.
    """
    todo = [s for s in schedules if s.get("id")]
    if not todo:
        return
    try:
        ltm = await repo.get_user_ltm(user_id=user_id)
        people = ltm.get("people") if isinstance(ltm, dict) else None
        events = [
            {"schedule_id": str(s["id"]), "title": s.get("title") or "", "links": schedule_links(s, people)}
            for s in todo
        ]
        done = await repo.project_graph_events(user_id=user_id, events=events)
    except Exception:
        logger.exception("그래프 투영 실패 | user_id=%s events=%d", user_id, len(todo))
        return
    if done != len(events):
        # 투영 사이에 삭제됐거나 본인 일정이 아니면 DB가 건너뛴다
        logger.warning("그래프 투영 일부 건너뜀 | user_id=%s requested=%d done=%s", user_id, len(events), done)


async def fetch_slot_evidence(repo: ScheduleRepository, user_id: str, categories: list[str]) -> str:
    """카테고리 × 시간대별 별점 건수·평균 → [근거] 텍스트. 기록이 없거나 실패하면 ""."""
    cats = sorted({c.strip() for c in categories if c and c.strip()})
    if not cats:
        return ""
    try:
        rows = await repo.get_slot_evidence(user_id=user_id, categories=cats)
    except Exception:
        logger.exception("시간대 근거 조회 실패 | user_id=%s", user_id)
        return ""
    order = list(SLOT_LABELS)
    rows = sorted(rows, key=lambda r: (r["category"], order.index(r["timeslot"]) if r["timeslot"] in order else len(order)))
    lines = [
        f"- {r['category']} × {SLOT_LABELS.get(r['timeslot'], r['timeslot'])}: 별점 {r['rated']}건 평균 {r['avg_rating']}점"
        for r in rows
    ]
    return f"{_EVIDENCE_HEADER}\n" + "\n".join(lines) if lines else ""


async def fetch_person_evidence(
    repo: ScheduleRepository,
    user_id: str,
    names: list[str],
    *,
    until_date: str,
    exclude_id: str | None = None,
    people: dict | None = None,
) -> str:
    """상대 인물별 지난 일정 건수·별점 평균(until_date까지, exclude_id 제외) → [근거] 텍스트. 없거나 실패하면 "".

    people(LTM 인물 기억)을 주면 투영과 같은 키(find_person)로 찾는다 — 회사명을 붙여 적어도 지난 일정을 센다.
    """
    by_key: dict[str, str] = {}
    for name in names:
        by_key.setdefault(find_person(people, name) or person_key(name), name)
    by_key.pop("", None)
    if not by_key:
        return ""
    try:
        rows = await repo.get_connected_insights(
            user_id=user_id, node_type="person", keys=list(by_key), until=until_date or None, exclude_id=exclude_id,
        )
    except Exception:
        logger.exception("인물 근거 조회 실패 | user_id=%s", user_id)
        return ""
    found = {r["key"]: r for r in rows}
    lines = []
    for key, name in by_key.items():  # with_who에 적힌 순서대로
        r = found.get(key)
        if not r:
            continue
        past = (
            f"지난 {r['events']}건 중 별점 {r['rated']}건 평균 {r['avg_rating']}점"
            if r.get("rated") else f"지난 {r['events']}건, 별점 기록 없음"
        )
        lines.append(f"- {name}: 이번이 {r['events'] + 1}번째 만남 · {past} · 마지막 {r['last_date']}")
    return f"{_EVIDENCE_HEADER}\n" + "\n".join(lines) if lines else ""


def _avg(ratings: list[float]) -> float | None:
    """평균 별점을 소수 첫째 자리에서 사사오입한다(SQL round와 같은 규칙 — Graph 탭과 [근거]의 숫자가 어긋나지 않게)."""
    if not ratings:
        return None
    return float(Decimal(str(sum(ratings) / len(ratings))).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def build_graph(rows: list[dict]) -> dict:
    """Graph 탭 원자료(repository.get_graph_rows) → {summary, nodes, links}.

    nodes: 개체별 일정 건수·별점 건수·평균·마지막 날짜 (get_connected_insights와 같은 정의)
    links: 같은 일정에 함께 기록된, 유형이 다른 개체 쌍과 그 일정들의 같은 통계
    """
    events: dict[int, dict] = {}
    entities: dict[int, dict] = {}
    for r in rows:
        ev, ent = r.get("event") or {}, r.get("entity") or {}
        if ev.get("id") is None or ent.get("id") is None:
            continue
        schedule = ev.get("schedule") or {}
        event = events.setdefault(ev["id"], {"rating": schedule.get("rating"), "date": schedule.get("date"), "members": set()})
        event["members"].add(ent["id"])
        entities.setdefault(ent["id"], {"id": ent["id"], "type": ent["node_type"], "key": ent["key"], "label": ent["label"]})

    def stats(event_ids: list[int]) -> dict:
        ratings = [events[i]["rating"] for i in event_ids if events[i]["rating"] is not None]
        dates = [events[i]["date"] for i in event_ids if events[i]["date"]]
        return {"events": len(event_ids), "rated": len(ratings), "avg_rating": _avg(ratings), "last_date": max(dates, default=None)}

    by_node: dict[int, list[int]] = defaultdict(list)
    by_pair: dict[tuple[int, int], list[int]] = defaultdict(list)
    for event_id, event in events.items():
        members = sorted(event["members"])
        for node_id in members:
            by_node[node_id].append(event_id)
        for a, b in combinations(members, 2):
            if entities[a]["type"] != entities[b]["type"]:  # 같은 레인(유형)끼리는 잇지 않는다
                by_pair[(a, b)].append(event_id)

    dates = [e["date"] for e in events.values() if e["date"]]
    return {
        "summary": {  # 첫 기록부터 지금까지 전체 — 화면이 기간을 '첫날 ~ 오늘'로 밝히는 근거
            "events": len(events),
            "rated": sum(e["rating"] is not None for e in events.values()),
            "first_date": min(dates, default=None),
            "last_date": max(dates, default=None),
        },
        "nodes": [{**entities[n], **stats(ids)} for n, ids in by_node.items()],
        "links": [{"source": a, "target": b, **stats(ids)} for (a, b), ids in by_pair.items()],
    }
