"""app/utils/time.py 변환 로직 테스트."""
import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.utils.time import format_time, parse_time_to_float


def test_parse_time_to_float_colon_format():
    assert parse_time_to_float("09:30") == 9.5


def test_parse_time_to_float_numeric_string():
    assert parse_time_to_float("9") == 9.0


def test_parse_time_to_float_passthrough_number():
    assert parse_time_to_float(9.5) == 9.5


def test_parse_time_to_float_none_uses_default():
    assert parse_time_to_float(None, default=7.0) == 7.0


def test_parse_time_to_float_invalid_falls_back_to_default():
    assert parse_time_to_float("garbage", default=0.0) == 0.0


def test_format_time_basic():
    assert format_time(9.5) == "09:30"


def test_format_time_midnight_wrap():
    # 24.5시간 = 익일 00:30
    assert format_time(24.5) == "00:30"
