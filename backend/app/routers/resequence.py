"""재배치(Resequence) 의미론적 Delta 학습 파이프라인.

설계 원칙:
- LLM/AI API 호출 금지 — 순수 Python 알고리즘으로 정형 데이터 생성
- 정형 데이터 저장 → 추후 주기적 자연어 증류(Distillation) 아키텍처
- 핵심 학습 신호: '무엇을 언제로 옮겼는가' (시간적 선호) + '무엇 옆에 두었는가' (맥락적 선호)
"""
from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.core.auth import CurrentUserDep
from app.core.deps import RepoDep

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/resequence")


# ── 시간대 분류 ───────────────────────────────────────────────────
TimeBlock = Literal["Morning", "Afternoon", "Evening", "Night"]

_TIME_BLOCK_RANGES: list[tuple[TimeBlock, float, float]] = [
    ("Morning",   6.0,  12.0),
    ("Afternoon", 12.0, 17.0),
    ("Evening",   17.0, 21.0),
    ("Night",     21.0, 30.0),  # 30.0: 익일 6시 이전까지 포괄
]

_TIME_BLOCK_ORDER: dict[str, int] = {
    "Morning": 0, "Afternoon": 1, "Evening": 2, "Night": 3,
}


def classify_time_block(hour: float) -> TimeBlock:
    """float hour(예: 9.5 = 09:30) → 시간대 문자열."""
    if hour < 6.0:
        return "Night"
    for name, start, end in _TIME_BLOCK_RANGES:
        if start <= hour < end:
            return name
    return "Night"


def compute_delta_type(
    actual: TimeBlock,
    ideal: TimeBlock,
) -> Literal["PULLED_FORWARD", "PUSHED_BACK", "NO_CHANGE"]:
    """시간대 이동 방향 계산.

    PULLED_FORWARD  : 이상 시간대가 실제보다 이른 시간대 (예: Evening → Morning)
    PUSHED_BACK     : 이상 시간대가 실제보다 늦은 시간대 (예: Morning → Night)
    NO_CHANGE       : 같은 시간대
    """
    actual_ord = _TIME_BLOCK_ORDER.get(actual, 0)
    ideal_ord  = _TIME_BLOCK_ORDER.get(ideal, 0)
    if ideal_ord < actual_ord:
        return "PULLED_FORWARD"
    elif ideal_ord > actual_ord:
        return "PUSHED_BACK"
    else:
        return "NO_CHANGE"


# ── 스키마 ───────────────────────────────────────────────────────
class IdealItem(BaseModel):
    id: str
    position: int  # 0-indexed 이상적 위치


class LearnRequest(BaseModel):
    date: str
    ideal_sequence: list[IdealItem]


# ── 엔드포인트 ────────────────────────────────────────────────────
@router.post("/learn", status_code=status.HTTP_201_CREATED)
async def learn_preference(
    req: LearnRequest,
    repo: RepoDep,
    user_id: CurrentUserDep,
):
    """이상적 스케줄 재배치 → 의미론적 Delta 추출 → reflection_deltas 적재.

    알고리즘 (LLM 호출 없음):
      1. 실제 일정을 hour 오름차순 정렬 → 각 일정의 실제 시간대(actual_time_block) 확정
      2. 이상적 배열의 position i 번째 item은
         '실제 정렬 기준 i번째 시간 슬롯'으로 이동하고 싶다는 의미로 해석
         → ideal_time_block = 실제 정렬[i].hour 의 시간대
      3. 이상적 배열에서 직전/직후 일정의 category → adjacent_before/after
      4. actual_time_block vs ideal_time_block → delta_type
    """
    # 1. 실제 일정 조회 (hour 오름차순)
    actual_schedules = await repo.list_by_date(user_id=user_id, date=req.date)
    actual_sorted    = sorted(actual_schedules, key=lambda x: x["hour"])
    actual_by_id     = {str(s["id"]): s for s in actual_schedules}

    if not actual_by_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="해당 날짜에 일정이 없습니다.",
        )

    # 2. 이상적 배열을 position 오름차순 정렬
    ideal_sorted = sorted(req.ideal_sequence, key=lambda x: x.position)

    # 유효성 검증: 실제 일정에 없는 id 필터
    ideal_valid = [
        item for item in ideal_sorted
        if item.id in actual_by_id
    ]
    if not ideal_valid:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="이상적 배열에 유효한 일정이 없습니다. 최소 1개 이상 배치해 주세요.",
        )

    # 3. 각 이상적 위치(i)의 ideal_time_block = 실제 정렬[i]의 시간대
    #    (i >= len(actual_sorted) 이면 마지막 슬롯 반복)
    def ideal_time_block_at(position: int) -> TimeBlock:
        idx = min(position, len(actual_sorted) - 1)
        return classify_time_block(float(actual_sorted[idx]["hour"]))

    # 4. Delta 레코드 생성
    deltas: list[dict] = []
    for i, item in enumerate(ideal_valid):
        s = actual_by_id[item.id]

        actual_block = classify_time_block(float(s.get("hour", 0)))
        ideal_block  = ideal_time_block_at(i)

        # 직전/직후 인접 일정의 category (이상적 배열 기준)
        before_item = ideal_valid[i - 1] if i > 0 else None
        after_item  = ideal_valid[i + 1] if i < len(ideal_valid) - 1 else None

        before_sched = actual_by_id.get(before_item.id) if before_item else None
        after_sched  = actual_by_id.get(after_item.id)  if after_item  else None

        adjacent_before = before_sched.get("category") if before_sched else None
        adjacent_after  = after_sched.get("category")  if after_sched  else None

        deltas.append({
            "user_id":           user_id,
            "date":              req.date,
            "schedule_id":       item.id,
            "schedule_title":    s.get("title", ""),
            "category":          s.get("category", ""),
            "actual_time_block": actual_block,
            "ideal_time_block":  ideal_block,
            "adjacent_before":   adjacent_before,
            "adjacent_after":    adjacent_after,
            "delta_type":        compute_delta_type(actual_block, ideal_block),
        })

    try:
        await repo.insert_reflection_deltas(deltas=deltas)
    except Exception:
        logger.exception(
            "reflection_deltas 저장 실패 | user_id=%s date=%s", user_id, req.date,
        )
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="학습 데이터 저장에 실패했습니다.",
        )

    # 로그: 의미 있는 이동(NO_CHANGE 제외)만 별도 카운팅
    moved = sum(1 for d in deltas if d["delta_type"] != "NO_CHANGE")
    logger.info(
        "reflection_deltas 저장 완료 | user_id=%s date=%s total=%d moved=%d",
        user_id, req.date, len(deltas), moved,
    )

    return {
        "message":       "학습 완료",
        "learned_count": len(deltas),
        "moved_count":   moved,
        "date":          req.date,
    }
