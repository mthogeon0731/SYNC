"""행복 보고서(Happiness Report) API 라우터.

이슈 #8 수정: 함수 내부 중복 import datetime 제거
이슈 #9 수정: 레이더 미분류 데이터 '기타' 버킷 추가
이슈 #10 수정: f-string 로깅 → % 포맷 스타일
"""
from __future__ import annotations

import datetime
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.core.auth import CurrentUserDep
from app.core.config import get_settings
from app.core.deps import OpenAIDep, RepoDep
from app.core.limits import user_budget
from app.services.ai import AIBusyError, _create_completion
from app.utils.time import format_time, kst_today

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

_MIN_RECORDS = 3
# 리포트 생성(두 경로 공용)의 사용자 기준 한도 — 주 단위 경로는 IP 정책 표에 없어 기본 한도뿐이었다
_REPORT_BUDGET = Depends(user_budget("ai", "report", get_settings().rate_limit_report))


# ── 응답 모델 ─────────────────────────────────────────────────────
class HappinessReportResponse(BaseModel):
    report: str = Field(description="AI가 생성한 행복 보고서")
    has_enough_data: bool = Field(description=f"별점 데이터가 {_MIN_RECORDS}개 이상인지 여부")
    record_count: int = Field(description="분석에 사용된 데이터 수")
    trend: Optional[List[Dict[str, Any]]] = Field(default=[], description="요일별 평균 행복도")
    radar: Optional[List[Dict[str, Any]]] = Field(default=[], description="핵심 행복 요인")


class WeekReport(BaseModel):
    content: str = Field(description="AI가 생성한 주간 리포트 본문")
    created_at: Optional[str] = Field(default=None, description="분석 시각(ISO)")
    record_count: int = Field(description="그 주 별점 건수")
    avg_rating: float = Field(description="그 주 평균 별점(5점 만점, 소수 1자리)")
    days_rated: int = Field(description="별점이 있는 날 수(0~7)")
    trend: List[Dict[str, Any]] = Field(description="월~일 7개 {day, score(평균, 기록 없으면 0.0), count}")
    radar: List[Dict[str, Any]] = Field(description="행복 요인 5개 {subject, value(0~100)}")


class WeekReportResponse(BaseModel):
    week_start: str = Field(description="그 주 월요일 (YYYY-MM-DD)")
    week_end: str = Field(description="그 주 일요일 (YYYY-MM-DD)")
    in_progress: bool = Field(description="아직 일요일이 지나지 않은 주(KST) — 분석할 수 없다")
    rated_count: int = Field(description="지금 그 주에 있는 별점 건수 (리포트 없음·3건 미만 판단용)")
    report: Optional[WeekReport] = Field(default=None, description="그 주 리포트 (없으면 null)")


# ── 프롬프트 상수 ─────────────────────────────────────────────────
# 첫 줄은 숫자가 든 발견 한 문장(라벨 없음). 제안은 기록 속 활동만 — 자기계발서식 일반 조언 방지. 화면은 평문 렌더.
_REPORT_SYSTEM_PROMPT = """당신은 SYNC의 데이터 애널리스트입니다. 사용자의 최근 일정과 별점(5점 만점) 기록을 읽고, 본인도 몰랐던 패턴을 짚어 주는 리포트를 씁니다.

[작성 원칙]
1. 첫 줄은 이번 기록에서 가장 큰 발견 하나를 숫자와 함께 한 문장으로. 라벨 없이 바로 시작하세요 (예: "사람과 함께한 일정 6건 평균은 4.3점, 혼자 한 업무 7건은 2.6점이었습니다.").
2. 모든 주장에 근거를 붙이세요. 건수·평균·요일·시간대·동행·실제 일정 제목·회고 인용 중 둘 이상. 건수와 평균은 [집계]의 값을 그대로 쓰고 직접 계산하지 마세요. 회고가 있으면 그대로 인용하세요. 기록이 5건 이하면 "표본이 적어 경향만 봅니다"라고 한 줄 밝히세요.
3. 다음 주 제안은 기록에 있는 활동을 늘리거나·옮기거나·줄이는 것만 (예: "별점 5점이었던 '아침 러닝'을 이번 주 2회로"). 기록에 없는 새 습관이나 일반 조언("수면을 충분히", "스트레스 관리")은 금지.
4. 해당 구간에 일정이 없으면 그 글머리를 통째로 생략하세요(예: 2.5점 이하가 없으면 '에너지가 빠진 순간' 생략). 없는 패턴을 만들지 마세요.
5. 톤은 건조한 경어체. 위로·칭찬·감탄 금지. 마크다운(#, **, ```) 금지, '•' 글머리 기호와 줄바꿈만. 전체 500자 이내.

[출력 형식]
<첫 줄: 가장 큰 발견 한 문장>
<둘째 줄(기록이 5건 이하일 때만): 표본이 적어 경향만 봅니다.>

• 높았던 순간 — 4점 이상 일정의 공통점 (활동명·시간대·동행 중 근거 있는 것)
• 에너지가 빠진 순간 — 2.5점 이하 일정의 패턴과 원인 추정 (회고 인용 포함)
• 다음 주 한 가지 — 기록 속 활동으로 만든 실행 1~2개"""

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


def _build_data_summary(records: list[dict]) -> str:
    """리포트 입력 한 줄 = 날짜 시각 [카테고리] 제목 (소요 Nh, 동행: X) → 별점 N/5 | 회고: "…". 동행·회고는 있을 때만."""
    lines = []
    for r in records:
        hour = r.get("hour")
        when = f"{r.get('date', '')} {format_time(hour)}" if isinstance(hour, (int, float)) else f"{r.get('date', '')}"
        who = f", 동행: {r['with_who']}" if r.get("with_who") else ""
        note = f' | 회고: "{r["rating_note"]}"' if r.get("rating_note") else ""
        lines.append(
            f"- {when} [{r.get('category', '기타')}] {r.get('title', '')} "
            f"(소요: {r.get('duration', '?')}h{who}) → 별점: {r.get('rating', '?')}/5{note}"
        )
    return "\n".join(lines)


def _build_stats(records: list[dict]) -> str:
    """시간대·동행·카테고리별 건수·평균을 코드가 계산해 [집계]로 전달 — 모델의 산술 오류 방지."""
    rated = [r for r in records if isinstance(r.get("rating"), (int, float))]
    if not rated:
        return ""

    def avg(xs: list[float]) -> float:
        return round(sum(xs) / len(xs), 1)

    def group(key) -> str:
        buckets: dict[str, list[float]] = {}
        for r in rated:
            buckets.setdefault(key(r), []).append(float(r["rating"]))
        return " | ".join(f"{k} {len(v)}건 평균 {avg(v)}" for k, v in buckets.items())

    def slot(r: dict) -> str:
        h = r.get("hour")
        if not isinstance(h, (int, float)):
            return "시각 미상"
        return "오전" if h < 12 else "오후" if h < 18 else "저녁"

    ratings = [float(r["rating"]) for r in rated]
    return "\n".join([
        f"전체 {len(rated)}건 평균 {avg(ratings)}",
        f"4점 이상 {sum(x >= 4 for x in ratings)}건 | 2.5점 이하 {sum(x <= 2.5 for x in ratings)}건",
        "시간대: " + group(slot),
        "동행: " + group(lambda r: "함께" if r.get("with_who") else "혼자"),
        "카테고리: " + group(lambda r: r.get("category") or "기타"),
    ])


def _build_user_prompt(records: list[dict]) -> str:
    return (
        f"다음은 사용자의 최근 일정과 별점(5점 만점) 기록입니다.\n\n{_build_data_summary(records)}\n\n"
        f"[집계 — 건수·평균은 이 값을 그대로 쓰세요]\n{_build_stats(records)}\n\n"
        "'주간 행복 리포트'를 작성해주세요."
    )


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

    # 트렌드 포맷 — count: 요일 막대 아래 '월 2'처럼 건수를 함께 보여 준다
    trend = [
        {"day": day, "score": round(sum(scores) / len(scores), 1) if scores else 0.0, "count": len(scores)}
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
@router.get(
    "/reports/happiness",
    response_model=Optional[HappinessReportResponse],
    status_code=status.HTTP_200_OK,
)
async def get_latest_happiness_report(repo: RepoDep, user_id: CurrentUserDep):
    """가장 최근에 생성·저장된 행복 보고서 조회 (없으면 null).

    프론트가 페이지 진입·재조회 시 GET을 호출하는데 라우트가 없어(405) 생성한 리포트가 사라지던 문제 수정.
    """
    try:
        row = await repo.get_latest_happiness_report(user_id=user_id)
    except Exception:
        logger.exception("보고서 조회 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="데이터 조회 중 오류가 발생했습니다.")
    if not row:
        return None
    insights = row.get("key_insights") or {}
    return HappinessReportResponse(
        report=row.get("report_content") or "",
        has_enough_data=True,
        record_count=insights.get("record_count") or 0,
        trend=insights.get("trend") or [],
        radar=insights.get("radar") or [],
    )


@router.post(
    "/reports/happiness",
    response_model=HappinessReportResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_REPORT_BUDGET],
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

    # 1. AI 보고서 생성 — 집계(건수·평균)는 코드가 계산해 넣는다
    cfg = get_settings()
    user_prompt = _build_user_prompt(records)

    try:
        # 공용 호출 경로 사용 — 전역 동시성 제한·재시도·추론 모델 파라미터 정규화 일괄 적용
        report_text = (await _create_completion(
            openai,
            model=cfg.ai_model,
            messages=[
                {"role": "system", "content": _REPORT_SYSTEM_PROMPT},
                {"role": "user",   "content": user_prompt},
            ],
            temperature=0.4,
        )).strip()
    except AIBusyError:
        raise  # 503 + Retry-After (app/__init__.py)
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


# ── 주 단위 리포트 (월~일, KST) ───────────────────────────────────
# 위의 '최근 별점 30건' 리포트와 별개 경로 — 병합 뒤 web·api가 따로 배포되는 동안 옛 화면이 깨지지 않게 둘 다 둔다
_WEEK_IN_PROGRESS_MSG = "이번 주는 일요일이 지나면 분석합니다."


def _week_of(start: Optional[datetime.date], today: datetime.date) -> tuple[datetime.date, datetime.date]:
    """start가 속한 주의 월요일·일요일. start가 없으면 오늘 기준 바로 지난 주."""
    anchor = start or (today - datetime.timedelta(days=7))
    monday = anchor - datetime.timedelta(days=anchor.weekday())
    return monday, monday + datetime.timedelta(days=6)


def _week_stats(records: list[dict]) -> dict:
    """주 리포트 통계 — 건수·평균·별점 있는 날 수·요일별(평균·건수)·레이더. 모델이 아니라 코드가 센다."""
    rated = [r for r in records if isinstance(r.get("rating"), (int, float)) and r["rating"] > 0]
    trend, radar = _compute_stats(rated)
    return {
        "record_count": len(rated),
        # 반올림하지 않는다 — 화면이 이 값으로 100점 점수를 계산하므로 0.1 단위로 줄이면 점수가 짝수로만 나온다
        "avg_rating": sum(float(r["rating"]) for r in rated) / len(rated) if rated else 0.0,
        "days_rated": len({str(r.get("date", ""))[:10] for r in rated}),
        "trend": trend,
        "radar": radar,
    }


def _week_response(
    monday: datetime.date, sunday: datetime.date, today: datetime.date, rated_count: int, row: Optional[dict],
) -> WeekReportResponse:
    report = None
    if row:
        ins = row.get("key_insights") or {}
        report = WeekReport(
            content=row.get("report_content") or "",
            created_at=row.get("created_at"),
            record_count=ins.get("record_count") or 0,
            avg_rating=ins.get("avg_rating") or 0.0,
            days_rated=ins.get("days_rated") or 0,
            trend=ins.get("trend") or [],
            radar=ins.get("radar") or [],
        )
    return WeekReportResponse(
        week_start=monday.isoformat(),
        week_end=sunday.isoformat(),
        in_progress=sunday >= today,
        rated_count=rated_count,
        report=report,
    )


@router.get("/reports/happiness/week", response_model=WeekReportResponse, status_code=status.HTTP_200_OK)
async def get_week_happiness_report(
    repo: RepoDep,
    user_id: CurrentUserDep,
    start: Optional[datetime.date] = Query(default=None, description="그 주의 아무 날 (생략하면 지난 주)"),
):
    """그 주(월~일, KST)의 주 단위 리포트와 지금 별점 건수 — 리포트가 없으면 report null."""
    today = kst_today()
    monday, sunday = _week_of(start, today)
    try:
        records = await repo.get_rated_records_between(user_id=user_id, start=monday.isoformat(), end=sunday.isoformat())
        row = await repo.get_week_happiness_report(user_id=user_id, week_start=monday.isoformat())
    except Exception:
        logger.exception("주 리포트 조회 실패 | user_id=%s week=%s", user_id, monday)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="데이터 조회 중 오류가 발생했습니다.")
    return _week_response(monday, sunday, today, len(records), row)


@router.post(
    "/reports/happiness/week",
    response_model=WeekReportResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_REPORT_BUDGET],
)
async def generate_week_happiness_report(
    repo: RepoDep,
    openai: OpenAIDep,
    user_id: CurrentUserDep,
    start: Optional[datetime.date] = Query(default=None, description="그 주의 아무 날 (생략하면 지난 주)"),
):
    """그 주 별점 기록으로 주 단위 리포트 생성·저장.

    진행 중인 주는 409, 별점 3건 미만이면 AI 호출·저장 없이 report null.
    """
    today = kst_today()
    monday, sunday = _week_of(start, today)
    if sunday >= today:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=_WEEK_IN_PROGRESS_MSG)
    try:
        records = await repo.get_rated_records_between(user_id=user_id, start=monday.isoformat(), end=sunday.isoformat())
    except Exception:
        logger.exception("주 리포트 데이터 조회 실패 | user_id=%s week=%s", user_id, monday)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="데이터 조회 중 오류가 발생했습니다.")
    if len(records) < _MIN_RECORDS:
        return _week_response(monday, sunday, today, len(records), None)

    cfg = get_settings()
    try:
        content = (await _create_completion(
            openai,
            model=cfg.ai_model,
            messages=[
                {"role": "system", "content": _REPORT_SYSTEM_PROMPT},
                {"role": "user",   "content": _build_user_prompt(records)},
            ],
            temperature=0.4,
        )).strip()
    except AIBusyError:
        raise
    except Exception:
        logger.exception("주 리포트 AI 생성 실패 | user_id=%s week=%s records=%d", user_id, monday, len(records))
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="AI 보고서 생성 중 오류가 발생했습니다.")

    row = {
        "report_content": content,
        "key_insights":   {"scope": "week", **_week_stats(records)},
        # 저장 값과 응답 값이 같도록 분석 시각을 직접 넣는다
        "created_at":     datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    try:
        await repo.insert_happiness_report(data={
            "user_id":         user_id,
            "week_start_date": monday.isoformat(),
            "week_end_date":   sunday.isoformat(),
            **row,
        })
    except Exception:
        # 아카이브 실패는 응답을 막지 않음 (기존 리포트와 같은 best-effort) — 다음 조회 때는 리포트 없음으로 보인다
        logger.warning("주 리포트 저장 실패 (응답은 정상 반환) | user_id=%s week=%s", user_id, monday)
    return _week_response(monday, sunday, today, len(records), row)
