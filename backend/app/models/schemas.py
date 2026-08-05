"""API 요청/응답 및 AI 출력 검증 Pydantic 스키마."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.utils.time import parse_time_to_float

# ── 허용 카테고리 리터럴 타입 ──────────────────────────────────────
ScheduleCategory = Literal[
    "식사", "카페", "운동", "학업", "업무",
    "여가", "데이트", "쇼핑", "문화생활", "휴식",
]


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


# ── HTTP 요청 모델 ─────────────────────────────────────────────────
class InsightRequest(BaseModel):
    title:    str
    date:     str
    hour:     Any
    duration: float
    location: str = ""
    with_who: str = Field(default="", alias="withWho")

    model_config = {"populate_by_name": True}


class ScheduleUpdateRequest(BaseModel):
    """프론트엔드 camelCase → snake_case 통합.

    withWho → with_who, timeStr → time_str alias 자동 매핑.
    hour 필드는 validator에서 float으로 강제 변환.
    """
    title:    Optional[str]   = None
    date:     Optional[str]   = None
    hour:     Optional[Any]   = None
    duration: Optional[float] = None
    location: Optional[str]   = None
    address:  Optional[str]   = None
    dest_lat: Optional[float] = Field(default=None, alias="destLat")
    dest_lng: Optional[float] = Field(default=None, alias="destLng")
    with_who: Optional[str]   = Field(default=None, alias="withWho")
    category: Optional[str]   = None
    insight:  Optional[str]   = None
    memo:     Optional[str]   = None
    rating:      Optional[float] = None
    rating_note: Optional[str]   = Field(default=None, alias="ratingNote")
    time_str:    Optional[str]   = Field(default=None, alias="timeStr")

    achievement:     Optional[str] = None
    physical_status: Optional[str] = None
    expense_context: Optional[str] = None
    meal_habit:      Optional[str] = None

    # 이동 정보 캐시 (null 전송 시 DB 초기화)
    transit_info: Optional[dict] = Field(default=None, alias="transitInfo")

    model_config = {"populate_by_name": True}

    @field_validator("hour", mode="before")
    @classmethod
    def coerce_hour(cls, v: Any) -> Optional[float]:
        return parse_time_to_float(v) if v is not None else None


# ── Ghost Block 추천 / 수락 모델 ──────────────────────────────────
class ScheduleSuggestion(BaseModel):
    original_id: str
    title:        str
    category:     str
    suggested_hour: float
    duration:     float
    reason:       str


class ScheduleCreateRequest(BaseModel):
    """Ghost Block 수락 시 AI 없이 직접 일정 생성."""
    title:    str
    category: str   = "여가"
    hour:     Any
    duration: float
    date:     str

    model_config = {"populate_by_name": True}

    @field_validator("hour", mode="before")
    @classmethod
    def coerce_hour(cls, v: Any) -> float:
        result = parse_time_to_float(v)
        return result if result is not None else 0.0


# ── HTTP 응답 모델 ─────────────────────────────────────────────────
class InsightResponse(BaseModel):
    insight: str