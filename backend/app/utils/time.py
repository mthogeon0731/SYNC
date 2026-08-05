"""시간 변환 유틸리티."""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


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
            h, m = s.split(":", 1)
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
