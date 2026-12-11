"""API 요청/응답 및 AI 출력 검증 Pydantic 스키마."""
from __future__ import annotations

import json
import math
from datetime import datetime
from typing import Annotated, Any, Literal, Optional

from pydantic import AfterValidator, BaseModel, Field, field_validator

from app.utils.time import parse_time_to_float

# ── 허용 카테고리 리터럴 타입 ──────────────────────────────────────
ScheduleCategory = Literal[
    "식사", "카페", "운동", "학업", "업무",
    "여가", "데이트", "쇼핑", "문화생활", "휴식",
]


def _as_text(v: Any) -> str:
    """AI가 숫자·배열로 응답해도 문자열로 정규화 (['김대표', '이팀장'] → '김대표, 이팀장')."""
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return ", ".join(str(x).strip() for x in v if x not in (None, ""))
    return str(v).strip()


def _valid_hour(v: Any) -> float:
    """요청 시각 검증 — 해석 불가·NaN·범위 밖 값을 00:00으로 조용히 바꾸지 않고 422로 거부."""
    hour = parse_time_to_float(v, default=math.nan)
    if not (math.isfinite(hour) and 0 <= hour < 24):
        raise ValueError("hour는 0 이상 24 미만의 시각이어야 합니다.")
    return hour


def _valid_date(v: Any) -> Any:
    """YYYY-MM-DD 형식·실존 날짜만 허용 (None은 호출부의 Optional 규칙을 따름)."""
    if v is not None:
        datetime.strptime(str(v), "%Y-%m-%d")
    return v


# ── AI 파싱 출력 검증 모델 (이슈 #5) ─────────────────────────────
class ParsedScheduleData(BaseModel):
    """LLM이 반환한 JSON을 Pydantic으로 검증.

    AI 환각(hallucination)으로 키가 누락되거나 타입이 틀려도
    기본값으로 안전하게 처리하며, DB에 쓰레기 데이터가 들어가는 것을 방지.
    """
    title:    str              = ""
    location: str              = ""
    address:  Optional[str]    = None
    with_who: Optional[str]    = Field(default=None, alias="withWho")
    category: ScheduleCategory = "여가"
    # 장소 유형 — "venue"(특정 상호·건물) | "area"(동네·역·거리처럼 범위) | ""(장소 없음). 장소 검색 질의 선택에 쓴다.
    location_kind: str = ""

    # 🌟 AI가 몰래 뽑아낼 4가지 히든 데이터 추가 (없을 수도 있으니 Optional 처리)
    achievement:     Optional[str] = None
    physical_status: Optional[str] = None
    expense_context: Optional[str] = None
    meal_habit:      Optional[str] = None

    model_config = {"populate_by_name": True}

    @field_validator("category", mode="before")
    @classmethod
    def coerce_category(cls, v: Any) -> str:
        """AI가 허용 목록 외의 카테고리를 반환할 경우 '여가'로 안전하게 폴백."""
        allowed = {
            "식사", "카페", "운동", "학업", "업무",
            "여가", "데이트", "쇼핑", "문화생활", "휴식",
        }
        return v if v in allowed else "여가"

    @field_validator("location_kind", mode="before")
    @classmethod
    def coerce_location_kind(cls, v: Any) -> str:
        """허용값(venue/area) 외는 "" — 이 필드 하나로 파싱 전체가 폴백되지 않게."""
        return v if v in ("venue", "area") else ""

    # 필드 하나의 타입 오류(null·숫자·배열)로 전체가 폴백되어 동행인·카테고리가 사라지지 않도록 필드 단위 정규화
    @field_validator("title", "location", mode="before")
    @classmethod
    def coerce_text(cls, v: Any) -> str:
        return _as_text(v)

    @field_validator(
        "address", "with_who", "achievement", "physical_status", "expense_context", "meal_habit",
        mode="before",
    )
    @classmethod
    def coerce_optional_text(cls, v: Any) -> Optional[str]:
        return _as_text(v) or None


# ── HTTP 요청 모델 ─────────────────────────────────────────────────
# 요청 문자열 상한 — 값이 그대로 LLM 프롬프트와 DB에 들어가므로 길이를 묶는다 (실사용 최대치의 몇 배로 넉넉하게)
_MAX_TITLE, _MAX_PLACE, _MAX_PEOPLE = 300, 200, 200
_MAX_MEMO, _MAX_NOTE, _MAX_INSIGHT, _MAX_TAG = 2000, 1000, 8000, 200
_MAX_ADDRESS = 300
_MAX_TRANSIT_INFO_CHARS = 4000


def _real_date(v: str) -> str:
    datetime.strptime(v, "%Y-%m-%d")  # 2026-02-31 같은 없는 날짜는 ValueError → 422
    return v


# 0을 채운 YYYY-MM-DD 형식의 실제 날짜 문자열 — 쿼리·본문에서 받은 값이 그대로 DB 필터와 문자열 비교에 쓰인다
DateStr = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$"), AfterValidator(_real_date)]


class InsightRequest(BaseModel):
    title:    str = Field(max_length=_MAX_TITLE)
    date:     str
    hour:     Any
    duration: float = Field(gt=0, le=24)
    location: str = Field(default="", max_length=_MAX_PLACE)
    with_who: str = Field(default="", alias="withWho", max_length=_MAX_PEOPLE)

    model_config = {"populate_by_name": True}

    check_date = field_validator("date")(_valid_date)
    check_hour = field_validator("hour", mode="before")(_valid_hour)


class ScheduleUpdateRequest(BaseModel):
    """프론트엔드 camelCase → snake_case 통합.

    withWho → with_who, timeStr → time_str alias 자동 매핑.
    hour 필드는 validator에서 float으로 강제 변환.
    """
    title:    Optional[str]   = Field(default=None, max_length=_MAX_TITLE)
    date:     Optional[str]   = None
    hour:     Optional[Any]   = None
    duration: Optional[float] = Field(default=None, gt=0, le=24)
    location: Optional[str]   = Field(default=None, max_length=_MAX_PLACE)
    address:  Optional[str]   = Field(default=None, max_length=_MAX_ADDRESS)
    dest_lat: Optional[float] = Field(default=None, alias="destLat", ge=-90, le=90)
    dest_lng: Optional[float] = Field(default=None, alias="destLng", ge=-180, le=180)
    with_who: Optional[str]   = Field(default=None, alias="withWho", max_length=_MAX_PEOPLE)
    category: Optional[str]   = Field(default=None, max_length=20)
    insight:  Optional[str]   = Field(default=None, max_length=_MAX_INSIGHT)
    memo:     Optional[str]   = Field(default=None, max_length=_MAX_MEMO)
    rating:      Optional[float] = Field(default=None, ge=0, le=5)
    rating_note: Optional[str]   = Field(default=None, alias="ratingNote", max_length=_MAX_NOTE)
    time_str:    Optional[str]   = Field(default=None, alias="timeStr", max_length=40)

    achievement:     Optional[str] = Field(default=None, max_length=_MAX_TAG)
    physical_status: Optional[str] = Field(default=None, max_length=_MAX_TAG)
    expense_context: Optional[str] = Field(default=None, max_length=_MAX_TAG)
    meal_habit:      Optional[str] = Field(default=None, max_length=_MAX_TAG)

    # 이동 정보 캐시 (null 전송 시 DB 초기화)
    transit_info: Optional[dict] = Field(default=None, alias="transitInfo")

    model_config = {"populate_by_name": True}

    @field_validator("hour", mode="before")
    @classmethod
    def coerce_hour(cls, v: Any) -> Optional[float]:
        return _valid_hour(v) if v is not None else None

    @field_validator("transit_info")
    @classmethod
    def small_transit_info(cls, v: Optional[dict]) -> Optional[dict]:
        """임의 JSON이 그대로 저장되는 칸이라 크기만 묶는다 (정상 값은 200자 안팎)."""
        if v is not None and len(json.dumps(v, ensure_ascii=False)) > _MAX_TRANSIT_INFO_CHARS:
            raise ValueError("transit_info가 너무 큽니다.")
        return v

    check_date = field_validator("date")(_valid_date)


# ── Ghost Block 추천 / 수락 모델 ──────────────────────────────────
class ScheduleSuggestion(BaseModel):
    original_id: str
    title:        str
    category:     str
    suggested_hour: float
    duration:     float
    reason:       str


class ScheduleCreateRequest(BaseModel):
    """Ghost Block 수락 시 AI 없이 직접 일정 생성.

    original_id가 오면 원본(어제 미완료 일정)의 동행인·장소를 이어받는다.
    """
    title:    str   = Field(max_length=_MAX_TITLE)
    category: str   = Field(default="여가", max_length=20)
    hour:     Any
    duration: float = Field(gt=0, le=24)
    date:     str
    original_id: Optional[str] = Field(default=None, max_length=64)

    model_config = {"populate_by_name": True}

    @field_validator("hour", mode="before")
    @classmethod
    def coerce_hour(cls, v: Any) -> float:
        # 기존: 해석 불가 값 → 0.0(00:00 일정 생성). 이제 422로 거부
        return _valid_hour(v)

    check_date = field_validator("date")(_valid_date)


class ResequenceItem(BaseModel):
    """드래그 재배열 한 건 — 저장소에는 id·hour만 넘어간다."""
    id:   str   = Field(max_length=64)
    hour: float = Field(ge=0, lt=24)


# ── HTTP 응답 모델 ─────────────────────────────────────────────────
class InsightResponse(BaseModel):
    insight: str