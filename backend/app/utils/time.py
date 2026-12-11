"""시간 변환 유틸리티."""
from __future__ import annotations

import datetime
import logging
import re
from typing import Any, Literal

logger = logging.getLogger(__name__)

TimeBlock = Literal["Morning", "Afternoon", "Evening", "Night"]

_KST = datetime.timezone(datetime.timedelta(hours=9))


def kst_today() -> datetime.date:
    """오늘 날짜(KST).

    일정 date는 KST로 저장되므로 서버 OS 시간대(Railway는 UTC)와 무관하게 날짜·주 경계를 KST로 센다.
    """
    return datetime.datetime.now(_KST).date()

_TIME_BLOCK_RANGES: list[tuple[TimeBlock, float, float]] = [
    ("Morning",   6.0,  12.0),
    ("Afternoon", 12.0, 17.0),
    ("Evening",   17.0, 21.0),
    ("Night",     21.0, 30.0),  # 30.0: 익일 6시 이전까지 포괄
]


def classify_time_block(hour: float) -> TimeBlock:
    """float hour(예: 9.5 = 09:30) → 시간대 문자열.

    재배치 학습(resequence)과 지식 그래프의 시간대 노드가 같은 구분을 쓴다.
    """
    if hour < 6.0:
        return "Night"
    for name, start, end in _TIME_BLOCK_RANGES:
        if start <= hour < end:
            return name
    return "Night"


def parse_time_to_float(raw_time: Any, default: float = 0.0) -> float:
    """프론트엔드에서 넘어온 시간 값을 소수점(시간)으로 안전하게 변환.

    Examples:
        "09:30" → 9.5
        9.5     → 9.5
        "9"     → 9.0
        None    → default
    """
    if raw_time is None:
        return default
    try:
        if isinstance(raw_time, (int, float)):
            return float(raw_time)
        s = str(raw_time).strip()
        if ":" in s:
            h, m = s.split(":")[:2]  # "09:30:00"(초 포함)도 허용
            return int(h) + int(m) / 60
        return float(s)
    except (ValueError, TypeError):
        logger.warning("시간 변환 실패: %r → 기본값 %s 사용", raw_time, default)
        return default


def format_time(decimal_hours: float) -> str:
    """소수점 시간을 HH:MM 문자열로 변환.

    Examples:
        9.5  → "09:30"
        23.0 → "23:00"
        24.5 → "00:30"  (자정 이후 wrap)
    """
    total_minutes = round(decimal_hours * 60)
    h, m = divmod(total_minutes, 60)
    return f"{h % 24:02d}:{m:02d}"


_WEEKDAYS_KO = "월화수목금토일"


def format_date(date: Any) -> str:
    """ISO 날짜에 한글 요일을 붙인다 — 프롬프트 속 상대 날짜('다음 주 화요일')를 모델이 M/D로 바꾸는 기준.

    Examples:
        "2026-11-06" → "2026-11-06(금)"
        None, ""     → ""  (날짜가 아니면 받은 값 그대로)
    """
    try:
        return f"{date}({_WEEKDAYS_KO[datetime.date.fromisoformat(str(date)).weekday()]})"
    except ValueError:
        return str(date or "")


_RELATIVE_DATE = re.compile(
    r"(?P<week>이번|다음)\s*주(?:\s*(?P<wd>[월화수목금토일])요일)?"  # 다음 주 화요일 / 다음 주(범위)
    r"|(?P<bare>[월화수목금토일])요일(?=\s*(?:까지|전))"              # 금요일 전·까지 (기한일 때만)
    r"|(?P<day>내일|모레)"
)


def annotate_relative_dates(text: str | None, base: Any) -> str:
    """회고·메모 속 상대 날짜 뒤에 기록 날짜(base)에서 센 M/D를 붙인다 — 모델이 요일을 세다 틀리지 않게.

    주는 월~일. 맨 요일은 '까지/전'이 붙은 기한일 때만, 기록 다음 날부터 가장 가까운 그 요일로 센다.
    Examples (base "2026-11-06" 금):
        "다음 주 화요일까지 회신" → "다음 주 화요일(11/10)까지 회신"
        "다음 주까지 결정"        → "다음 주(11/9~11/15)까지 결정"
    base가 날짜가 아니면 text 그대로.
    """
    text = text or ""
    try:
        base_day = datetime.date.fromisoformat(str(base))
    except ValueError:
        return text
    monday = base_day - datetime.timedelta(days=base_day.weekday())

    def md(d: datetime.date) -> str:
        return f"{d.month}/{d.day}"

    def note(m: re.Match) -> str:
        if m["week"]:
            start = monday + datetime.timedelta(weeks=1 if m["week"] == "다음" else 0)
            if not m["wd"]:
                return f"{m[0]}({md(start)}~{md(start + datetime.timedelta(days=6))})"
            day = start + datetime.timedelta(days=_WEEKDAYS_KO.index(m["wd"]))
        elif m["bare"]:
            day = base_day + datetime.timedelta(days=(_WEEKDAYS_KO.index(m["bare"]) - base_day.weekday() - 1) % 7 + 1)
        else:
            day = base_day + datetime.timedelta(days=1 if m["day"] == "내일" else 2)
        return f"{m[0]}({md(day)})"

    return _RELATIVE_DATE.sub(note, text)
