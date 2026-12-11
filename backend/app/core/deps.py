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
# FastAPI는 동기(def) 의존성을 요청마다 스레드풀에서 실행한다. 여기 공급자들은 만들어 둔 객체를 돌려주기만 하므로
# async로 둬 그 왕복을 없앤다 (요청당 CPU의 약 1/5이 스레드 왕복이었다 — 2026-11 실측)
async def _openai() -> AsyncOpenAI:
    return get_openai()


async def _supabase() -> AsyncClient:
    return get_supabase()


async def _http() -> httpx.AsyncClient:
    return get_http()


OpenAIDep   = Annotated[AsyncOpenAI,       Depends(_openai)]
SupabaseDep = Annotated[AsyncClient,       Depends(_supabase)]
HttpDep     = Annotated[httpx.AsyncClient, Depends(_http)]


# ── Repository (config.query_max_limit 주입) ──────────────────────
async def get_repo(db: SupabaseDep) -> ScheduleRepository:
    """Repository 생성 시 config의 hard_limit을 주입.

    hard_limit을 생성자 인자로 주입하여 테스트에서 쉽게 교체 가능.
    """
    cfg = get_settings()
    return ScheduleRepository(db, hard_limit=cfg.query_max_limit)


RepoDep = Annotated[ScheduleRepository, Depends(get_repo)]
