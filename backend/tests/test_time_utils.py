"""app/utils/time.py 변환 로직 테스트."""
import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.utils.time import annotate_relative_dates, format_date, format_time, parse_time_to_float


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


def test_format_date_appends_korean_weekday():
    assert format_date("2026-11-06") == "2026-11-06(금)"
    assert format_date("2026-11-08") == "2026-11-08(일)"  # 일요일 = weekday() 6, 목록 끝
    # 날짜가 아니면 받은 값 그대로 — 프롬프트 조립이 깨지지 않게
    assert format_date(None) == "" and format_date("") == "" and format_date("미정") == "미정"


def test_annotate_relative_dates_counts_from_record_date():
    # 리뷰 계정 회고 그대로 — 11/6(금)·11/5(목)·11/3(화)·11/8(일) 기록
    assert annotate_relative_dates("다음 주 화요일까지 회신하기로 함", "2026-11-06") == "다음 주 화요일(11/10)까지 회신하기로 함"
    assert annotate_relative_dates("다음 주까지 정하기로 함", "2026-11-06") == "다음 주(11/9~11/15)까지 정하기로 함"
    assert annotate_relative_dates("다음 주 월요일까지 받기로 함", "2026-11-05") == "다음 주 월요일(11/9)까지 받기로 함"
    assert annotate_relative_dates("금요일 전까지 보내기로 함", "2026-11-03") == "금요일(11/6) 전까지 보내기로 함"
    assert annotate_relative_dates("다음 주 우선순위를 정했다", "2026-11-08") == "다음 주(11/9~11/15) 우선순위를 정했다"  # 일요일 기록의 다음 주
    assert annotate_relative_dates("이번 주 금요일, 내일", "2026-11-05") == "이번 주 금요일(11/6), 내일(11/6)"
    # 기한이 아닌 맨 요일, 날짜가 아닌 기준은 그대로
    assert annotate_relative_dates("일요일 아침 러닝으로 한 주를 정리했다", "2026-11-01") == "일요일 아침 러닝으로 한 주를 정리했다"
    assert annotate_relative_dates("다음 주 화요일", None) == "다음 주 화요일" and annotate_relative_dates(None, "2026-11-06") == ""
