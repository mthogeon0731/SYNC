"""
SYNC API v2.3 — 진입점
실행: uvicorn main:app --reload
"""
from dotenv import load_dotenv

load_dotenv()  # .env 로드는 모든 import 전에 실행

from app.core.logging import configure_logging  # noqa: E402

configure_logging()

from app import app  # noqa: E402, F401  ← uvicorn이 바라보는 대상