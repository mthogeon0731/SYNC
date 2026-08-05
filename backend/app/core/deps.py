"""FastAPI 의존성 공급자 (Dependency Injection 허브).

테스트 시 app.dependency_overrides[get_repo] = lambda: MockRepo() 한 줄로 교체 가능.
"""
from __future__ import annotations

from typing import Annotated

import httpx
from fastapi import Depends
from openai import AsyncOpenAI
from supabase import AsyncClient

from app.core.config import get_settings
from app.core.state import get_http, get_openai, get_supabase
from app.db.repository import ScheduleRepository

# ── 원시 클라이언트 ────────────────────────────────────────────────
OpenAIDep   = Annotated[AsyncOpenAI,       Depends(get_openai)]
SupabaseDep = Annotated[AsyncClient,       Depends(get_supabase)]
HttpDep     = Annotated[httpx.AsyncClient, Depends(get_http)]


# ── Repository (config.query_max_limit 주입) ──────────────────────
def get_repo(db: SupabaseDep) -> ScheduleRepository:
    """Repository 생성 시 config의 hard_limit을 주입.

    hard_limit을 생성자 인자로 주입하여 테스트에서 쉽게 교체 가능.
    """
    cfg = get_settings()
    return ScheduleRepository(db, hard_limit=cfg.query_max_limit)


RepoDep = Annotated[ScheduleRepository, Depends(get_repo)]
