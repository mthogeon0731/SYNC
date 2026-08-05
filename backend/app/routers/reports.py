"""행복 보고서(Happiness Report) API 라우터.

이슈 #8 수정: 함수 내부 중복 import datetime 제거
이슈 #9 수정: 레이더 미분류 데이터 '기타' 버킷 추가
이슈 #10 수정: f-string 로깅 → % 포맷 스타일
"""
from __future__ import annotations

import datetime
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.core.auth import CurrentUserDep
from app.core.config import get_settings
from app.core.deps import OpenAIDep, RepoDep
from app.core.retry import with_openai_retry

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

_MIN_RECORDS = 3


# ── 응답 모델 ─────────────────────────────────────────────────────
class HappinessReportResponse(BaseModel):
    report: str = Field(description="AI가 생성한 행복 보고서")
    has_enough_data: bool = Field(description=f"별점 데이터가 {_MIN_RECORDS}개 이상인지 여부")
    record_count: int = Field(description="분석에 사용된 데이터 수")
    trend: Optional[List[Dict[str, Any]]] = Field(default=[], description="요일별 평균 행복도")
    radar: Optional[List[Dict[str, Any]]] = Field(default=[], description="핵심 행복 요인")


# ── 프롬프트 상수 ─────────────────────────────────────────────────
_REPORT_SYSTEM_PROMPT = (
    "당신은 사용자의 데이터를 분석하여 삶의 질을 높여주는 AI 데이터 애널리스트입니다.\n"
    "[분석 원칙]\n"
    "1. [High-Point]: 4.0점 이상 활동의 공통점을 찾습니다.\n"
    "2. [Energy-Drain]: 2.5점 이하 활동의 패턴과 원인을 분석합니다.\n"
    "3. [Action Item]: 내일부터 실행할 수 있는 구체적 행동 지침 1~2가지를 제시합니다.\n"
    "데이터에 기반한 냉철한 통찰을 글머리 기호로 가독성 있게 작성하세요."
)

_INSUFFICIENT_DATA_MSG = (
    f"아직 분석할 별점 데이터가 부족합니다 (현재 {{count}}개 / 최소 {_MIN_RECORDS}개 필요). "
    "더 많은 일정에 별점을 남겨주시면 정밀한 행복 보고서를 제공해 드리겠습니다."
)

_DAY_MAP = {0: "월", 1: "화", 2: "수", 3: "목", 4: "금", 5: "토", 6: "일"}

_RADAR_RULES: list[tuple[str, set, set]] = [
    # (버킷명, achievement 태그 집합, category 집합)
    ("성취 (ACH)", {"H", "M"}, {"업무", "학업", "개발", "프로젝트"}),
    ("신체 (PHY)", set(),       {"운동", "러닝", "헬스"}),
    ("지출 (EXP)", set(),       {"쇼핑", "지출", "재무"}),
    ("휴식 (REST)", set(),      {"휴식", "수면", "명상", "독서"}),
    ("관계 (REL)", set(),       {"데이트", "친구", "가족", "관계"}),
]


# ── AI 호출 래퍼 ──────────────────────────────────────────────────
@with_openai_retry
async def _call_report_ai(openai, system: str, user: str, model: str) -> str:
    res = await openai.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
        temperature=0.4,
    )
    return res.choices[0].message.content.strip()


def _build_data_summary(records: list[dict]) -> str:
    lines = [
        f"- {r.get('date', '')} [{r.get('category', '기타')}] "
        f"{r.get('title', '')} (소요: {r.get('duration', '?')}h) → 별점: {r.get('rating', '?')}/5"
        for r in records
    ]
    return "\n".join(lines)


def _compute_stats(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """요일별 트렌드 및 레이더 차트 데이터를 계산.

    이슈 #9 수정: 어떤 버킷에도 해당하지 않는 항목을 '기타' 버킷에 수집.
    이슈 #10 수정: f-string 로깅 제거.
    """
    trend_buckets: dict[str, list[float]] = {d: [] for d in _DAY_MAP.values()}
    radar_buckets: dict[str, list[float]] = {name: [] for name, _, _ in _RADAR_RULES}
    radar_buckets["기타"] = []  # 이슈 #9: 미분류 수집 버킷

    for r in records:
        rating = r.get("rating")
        if not rating or rating <= 0:
            continue

        # 요일 트렌드
        date_str = r.get("date", "")
        if date_str:
            try:
                day_str = _DAY_MAP[
                    datetime.datetime.strptime(date_str[:10], "%Y-%m-%d").weekday()
                ]
                trend_buckets[day_str].append(rating)
            except (ValueError, KeyError):
                # 이슈 #10 수정: % 포맷 스타일
                logger.warning("날짜 파싱 오류 | raw=%s", date_str)

        # 레이더 버킷 분류
        category    = r.get("category", "")
        ach_tag     = r.get("achievement", "") or ""
        phy_tag     = r.get("physical_status", "") or ""
        exp_tag     = r.get("expense_context", "") or ""

        classified = False
        for bucket_name, ach_set, cat_set in _RADAR_RULES:
            match = False
            if bucket_name == "성취 (ACH)" and (ach_tag in ach_set or category in cat_set):
                match = True
            elif bucket_name == "신체 (PHY)" and (phy_tag or category in cat_set):
                match = True
            elif bucket_name == "지출 (EXP)" and (exp_tag or category in cat_set):
                match = True
            elif bucket_name in ("휴식 (REST)", "관계 (REL)") and category in cat_set:
                match = True

            if match:
                radar_buckets[bucket_name].append(rating)
                classified = True
                break  # 최초 매칭 버킷에만 분류

        if not classified:
            radar_buckets["기타"].append(rating)  # 이슈 #9: 미분류

    # 트렌드 포맷
    trend = [
        {"day": day, "score": round(sum(scores) / len(scores), 1) if scores else 0.0}
        for day in ["월", "화", "수", "목", "금", "토", "일"]
        for scores in [trend_buckets[day]]
    ]

    # 레이더 포맷 (기타 버킷은 응답에서 제외 — 내부 통계용)
    radar = [
        {"subject": name, "value": int((sum(scores) / len(scores) / 5.0) * 100) if scores else 0}
        for name, scores in radar_buckets.items()
        if name != "기타"
    ]

    unclassified = len(radar_buckets["기타"])
    if unclassified:
        logger.info("레이더 미분류 레코드: %d건 (기타 버킷)", unclassified)

    return trend, radar


# ── 엔드포인트 ────────────────────────────────────────────────────
@router.post(
    "/reports/happiness",
    response_model=HappinessReportResponse,
    status_code=status.HTTP_200_OK,
)
async def generate_happiness_report(
    repo: RepoDep,
    openai: OpenAIDep,
    user_id: CurrentUserDep,
):
    """별점 기반 주간 행복 보고서 생성."""
    try:
        records = await repo.get_report_data(user_id=user_id, limit=30)
    except Exception:
        logger.exception("보고서 데이터 조회 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="데이터 조회 중 오류가 발생했습니다.")

    count = len(records)

    if count < _MIN_RECORDS:
        return HappinessReportResponse(
            report=_INSUFFICIENT_DATA_MSG.format(count=count),
            has_enough_data=False,
            record_count=count,
            trend=[],
            radar=[],
        )

    # 1. AI 보고서 생성
    cfg = get_settings()
    data_summary = _build_data_summary(records)
    user_prompt = (
        f"다음은 사용자의 최근 일정과 별점(5점 만점) 기록입니다.\n\n"
        f"{data_summary}\n\n'주간 행복 리포트'를 작성해주세요."
    )

    try:
        report_text = await _call_report_ai(
            openai, system=_REPORT_SYSTEM_PROMPT, user=user_prompt, model=cfg.ai_model
        )
    except Exception:
        logger.exception("AI 보고서 생성 실패 | user_id=%s records=%d", user_id, count)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="AI 보고서 생성 중 오류가 발생했습니다.")

    # 2. 통계 산출
    real_trend, real_radar = _compute_stats(records)

    # 3. 아카이브 저장 (이슈 #8 수정: 내부 import 제거 — 상단 import 사용)
    today      = datetime.date.today()
    week_start = today - datetime.timedelta(days=today.weekday())
    week_end   = week_start + datetime.timedelta(days=6)

    try:
        await repo.insert_happiness_report(data={
            "user_id":        user_id,
            "week_start_date": str(week_start),
            "week_end_date":   str(week_end),
            "report_content":  report_text,
            "key_insights":    {"trend": real_trend, "radar": real_radar, "record_count": count},
        })
    except Exception:
        # 아카이브 실패는 응답을 막지 않음 (best-effort)
        logger.warning("행복 보고서 DB 아카이브 실패 (응답 정상 반환) | user_id=%s", user_id)

    return HappinessReportResponse(
        report=report_text,
        has_enough_data=True,
        record_count=count,
        trend=real_trend,
        radar=real_radar,
    )
