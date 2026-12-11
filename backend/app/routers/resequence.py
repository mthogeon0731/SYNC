"""재배치(Resequence) 의미론적 Delta 학습 파이프라인.

설계 원칙:
- LLM/AI API 호출 금지 — 순수 Python 알고리즘으로 정형 데이터 생성
- 정형 데이터 저장 → 추후 주기적 자연어 증류(Distillation) 아키텍처
  (야간 증류 시각이 이미 지난 날짜의 재배치만 응답 후 BackgroundTask로 즉시 증류)
- 핵심 학습 신호: '무엇을 언제로 옮겼는가' (시간적 선호) + '무엇 옆에 두었는가' (맥락적 선호)
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from pydantic import BaseModel, Field

from app.core.auth import CurrentUserDep
from app.core.deps import RepoDep
from app.core.limits import within_budget
from app.core.state import get_openai, get_supabase
from app.db.repository import ScheduleRepository
from app.models.schemas import DateStr
from app.services.ai import AIBusyError, distill_daily_batch
from app.utils.time import TimeBlock, classify_time_block

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/resequence")

_KST = timezone(timedelta(hours=9))
# 야간 증류는 매일 02:00 KST에 전날분만 처리(scheduler_worker.py ltm_distill) → 날짜 D는 D 00:00 + 26시간 이후 다시 읽히지 않음
_NIGHTLY_DISTILL_LAG = timedelta(hours=26)
_RELEARN_PER_MIN = 5  # 지난 날짜 즉시 증류의 사용자 기준 분당 한도 (일일 상한은 settings.rate_limit_ai_daily)


async def _distill_missed_date(*, user_id: str, date: str, schedules: list[dict], deltas: list[dict]) -> None:
    """야간 증류가 이미 지나간 날짜의 Reflection을 즉시 증류 (BackgroundTask 전용)."""
    try:
        # BackgroundTask는 응답 후 실행되므로 lifespan 클라이언트로 새 Repository 생성 (schedules.py와 같은 방식)
        await distill_daily_batch(
            openai=get_openai(),
            repo=ScheduleRepository(get_supabase()),
            user_id=user_id,
            date=date,
            schedules=schedules,
            deltas=deltas,
        )
    except AIBusyError as exc:
        logger.warning("지난 날짜 Reflection 즉시 증류 건너뜀 | user_id=%s date=%s reason=%s", user_id, date, exc)
    except Exception:
        # distill_daily_batch는 야간 배치의 유저별 실패 집계를 위해 예외를 올리므로 여기서 기록
        logger.exception("지난 날짜 Reflection 즉시 증류 실패 | user_id=%s date=%s", user_id, date)


# ── 시간대 분류 (classify_time_block은 지식 그래프와 함께 쓰려고 app.utils.time으로 옮김) ──
_TIME_BLOCK_ORDER: dict[str, int] = {
    "Morning": 0, "Afternoon": 1, "Evening": 2, "Night": 3,
}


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
    id: str = Field(max_length=64)
    position: int = Field(ge=0, le=1000)  # 0-indexed 이상적 위치


class LearnRequest(BaseModel):
    date: DateStr
    ideal_sequence: list[IdealItem] = Field(max_length=200)


# ── 엔드포인트 ────────────────────────────────────────────────────
@router.post("/learn", status_code=status.HTTP_201_CREATED)
async def learn_preference(
    req: LearnRequest,
    repo: RepoDep,
    user_id: CurrentUserDep,
    background_tasks: BackgroundTasks,
):
    """이상적 스케줄 재배치 → 의미론적 Delta 추출 → reflection_deltas 적재.

    알고리즘 (LLM 호출 없음):
      1. 각 일정의 실제 hour → 실제 시간대(actual_time_block) 확정
      2. 이상적 배열의 position i 번째 item은
         '배치된 일정들이 실제로 차지하던 시간 슬롯 중 i번째'로 이동하고 싶다는 의미로 해석
         → ideal_time_block = 배치된 일정 hour 오름차순[i] 의 시간대
         (전체를 배치하면 기존 '그날 전체 정렬[i]'과 같은 결과)
      3. 이상적 배열에서 직전/직후 일정의 category → adjacent_before/after
      4. actual_time_block vs ideal_time_block → delta_type
      5. 같은 날짜의 기존 delta를 이번 배치로 교체 (재학습 중복 누적 방지)
    """
    # 같은 일정이 두 번 오면 delta가 중복 생성되고 슬롯 배정도 어긋남
    if len({item.id for item in req.ideal_sequence}) != len(req.ideal_sequence):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="이상적 배열에 중복된 일정이 있습니다.",
        )

    # 1. 실제 일정 조회
    actual_schedules = await repo.list_by_date(user_id=user_id, date=req.date)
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

    # 3. 각 이상적 위치(i)의 ideal_time_block = 배치된 일정들의 실제 슬롯(hour 오름차순) 중 i번째의 시간대
    #    (그날 전체 슬롯을 쓰면 일부만 배치했을 때 배치하지 않은 일정의 슬롯이 배정돼 거짓 이동이 기록됨)
    slot_hours = sorted(float(actual_by_id[item.id].get("hour", 0)) for item in ideal_valid)

    # 4. Delta 레코드 생성
    deltas: list[dict] = []
    for i, item in enumerate(ideal_valid):
        s = actual_by_id[item.id]

        actual_block = classify_time_block(float(s.get("hour", 0)))
        ideal_block  = classify_time_block(slot_hours[i])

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
        # 같은 날짜 재학습 시 이전 배치를 교체 — insert만 하면 delta가 중복 누적되어 야간 증류에서 과대 반영됨
        await (
            repo._db.table("reflection_deltas")
            .delete()
            .eq("user_id", user_id)
            .eq("date", req.date)
            .execute()
        )
        await repo.insert_reflection_deltas(deltas=deltas)
    except Exception:
        logger.exception(
            "reflection_deltas 저장 실패 | user_id=%s date=%s", user_id, req.date,
        )
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="학습 데이터 저장에 실패했습니다.",
        )

    # 야간 증류가 이미 지나간 날짜(D+1 02:00 이후)면 응답 후 즉시 증류 — 그대로 두면 이 delta는 어떤 배치에서도 읽히지 않음
    # 즉시 증류는 OpenAI 호출 — 같은 날짜를 반복 학습해 호출을 쌓지 못하게 사용자 한도 안에서만 돈다 (delta 저장은 위에서 끝남)
    missed_nightly = req.date <= (datetime.now(_KST) - _NIGHTLY_DISTILL_LAG).strftime("%Y-%m-%d")
    if missed_nightly and await within_budget(user_id, "ai", "relearn", _RELEARN_PER_MIN):
        background_tasks.add_task(
            _distill_missed_date,
            user_id=user_id,
            date=req.date,
            schedules=actual_schedules,
            deltas=deltas,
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
