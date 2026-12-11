<a name="english"></a>

<div align="center">

# SYNC

**A calendar that learns you**

An AI Life OS that distills your behavioral data into long-term memory and injects it back into every future recommendation.

[![Next.js](https://img.shields.io/badge/Next.js-16.4-000000?logo=nextdotjs&logoColor=white)](https://nextjs.org)
[![React](https://img.shields.io/badge/React-19.2-61DAFB?logo=react&logoColor=black)](https://react.dev)
[![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Python](https://img.shields.io/badge/Python-3.13+-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![Supabase](https://img.shields.io/badge/Supabase-Postgres_·_Auth-3ECF8E?logo=supabase&logoColor=white)](https://supabase.com)
[![OpenAI](https://img.shields.io/badge/OpenAI-API-412991?logo=openai&logoColor=white)](https://openai.com)
[![Tests](https://img.shields.io/badge/tests-239_passing-success)](#testing)

**English** · [한국어](#korean)

</div>

---

> [!NOTE]
> **This repository is a code showcase.**
> It is a curated snapshot of the SYNC codebase, published to demonstrate architecture and engineering decisions. Environment files, deployment configuration, and work-in-progress branches are excluded, so it will not run as-is without your own credentials and a Supabase project.
> Last refreshed from the main branch as of late November 2026.

> [!IMPORTANT]
> **This repository was re-created on 2026-12-12 because of personal information.**
> A file in the first snapshot (August 2026) contained personal information. To remove it completely, the original repository was deleted and created again under the same name. The commit history was rewritten without that file only; the code and documents are otherwise unchanged.

---

## Contents

- [What SYNC does](#what-sync-does)
- [Ghost Distillation](#ghost-distillation)
- [Architecture](#architecture)
- [Engineering Highlights](#engineering-highlights)
- [Security Design](#security-design)
- [Testing](#testing)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Running Locally](#running-locally)
- [Known Limitations](#known-limitations)

---

## What SYNC does

Google Calendar on day 3,650 is identical to Google Calendar on day one. It stores; it does not learn.

SYNC is built on the opposite premise: **every interaction should make the next recommendation better.** When you log a schedule, mark it complete, rate it, or drag your day into the shape it should have had, that signal is distilled in the background into a long-term memory (LTM) and injected into the system prompt of every subsequent AI call.

These features sit on top of that loop.

| Feature | What it does |
|---|---|
| **Ghost Block** | Yesterday's unfinished items reappear on today's timeline — not as a copy, but placed at the hour your LTM says that category actually performs well |
| **Meeting Prep Nudge** | 10, 15, or 30 minutes before a meeting (your choice), a briefing that combines what you remember about the other person, how past meetings with them went, any follow-ups you owe, and real-time public info |
| **Recovery Nudge** | After three or more back-to-back schedules, if the next 15 minutes are free, a 15-minute rest block is added to your calendar and you are told why (can be turned off in Settings) |
| **Reflection & Resequence** | At day's end, drag your actual day into your ideal day. The delta between the two is distilled back into LTM — user-taught personalization without model retraining |
| **Knowledge Graph** | The Graph tab shows the people, places, activities, and time slots in your history, with how often each appeared and how you rated it |

---

## Ghost Distillation

The core engine. Every schedule write triggers a FastAPI `BackgroundTask` that compresses new behavior into the user's LTM and personal glossary, and a nightly job distills the whole day once more.

```mermaid
flowchart LR
    A[User action<br/>schedule · rating · reflection · resequence] --> B[FastAPI BackgroundTask<br/>+ nightly job]
    B --> C[Distillation prompt<br/>+ existing LTM<br/>+ existing glossary]
    C --> D[LLM returns<br/>only what changed]
    D --> E[Pydantic validation<br/>hallucination guard]
    E --> M[Merge in code<br/>dedupe · resolve follow-ups]
    M --> F[(user_ltm)]
    M --> G[(user_glossary)]
    A --> K[Graph projection<br/>no LLM]
    K --> N[(graph_nodes · graph_edges)]
    F --> H[System prompt injection]
    G --> H
    N --> H
    H --> I[Next recommendation]
    I -.accumulates.-> A
```

### Design decision: LTM stores codes, never prose

The distillation prompt explicitly **forbids natural-language insights**:

```
Forbidden:  "The user reports high satisfaction when drinking tea in the evening"
Required:   {"cat": "업무", "time": "Morning", "score": "H", "note": "deep_work"}
```

Every LTM entry is a dict of codes and keywords, backed by a per-user glossary that maps codes to meanings (`L_CAFE1` = a place, `A_RUN` = an activity, `E_KJG` = a person). Two reasons:

1. **Token economics.** LTM is injected into the system prompt on every call. Prose grows linearly with usage and would eventually dominate the context window; codes stay flat.
2. **Machine readability.** Codes can be filtered, counted, and reasoned over programmatically — prose can only be re-read by another LLM.

The glossary is reused rather than regenerated: the prompt instructs the model to prefer existing codes and mint new ones only for genuinely new entities, so a person or place keeps a stable identifier across months of history.

### The model extracts, the code merges

The model never rewrites the memory. It returns only what is new or changed in the latest record, and `_merge_ltm` folds that delta into the stored LTM with plain code: duplicates are dropped, and patterns are updated key by key. A model that has a bad day can add a wrong fact, but it cannot rewrite or delete what is already stored. Only the merge drops entries, under fixed size caps, oldest first.

People get their own memory: role, organization, relation, and short facts of 30 characters or less. Anything you promised someone is stored with a `후속:` ("follow-up") prefix so the next meeting briefing can remind you. When a later record says it is done, the model returns that follow-up in `resolved` and the merge deletes it by exact match. `find_person` treats "Kim" and "Acme Ventures Kim" as the same person only when the extra words are that person's recorded organization.

### Evidence layer: a knowledge graph beside the LTM

The LTM says what tends to happen; the graph says how often it actually did. Each schedule is projected, without an LLM, into event, person, place, category, and time-slot nodes. Counts and average ratings are computed from the source `schedules` rows and handed to the model as an evidence block, so a briefing can say "3 meetings, average 2.7★" instead of guessing. The Graph tab reads the same tables.

### Hallucination defense

LLM output is never trusted directly. `_DistillResult` and `_AISuggestionItem` (Pydantic models) validate every response before it reaches the database; a malformed response is logged and skipped rather than persisted. The two writes — LTM and glossary — are attempted independently, so a failure in one does not discard the other.

```python
ltm_res, glossary_res = await asyncio.gather(
    repo.get_user_ltm(user_id=user_id),
    repo.get_user_glossary(user_id=user_id),
    return_exceptions=True,   # partial success is better than total failure
)
```

---

## Architecture

```
┌─────────────────┐        ┌──────────────────┐        ┌──────────────┐
│  Next.js 16     │  JWT   │   FastAPI        │        │  Supabase    │
│  App Router     │───────▶│   async native   │───────▶│  PostgreSQL  │
│  React 19       │        │                  │        │  + Auth      │
└─────────────────┘        └──────────────────┘        └──────────────┘
                                    │
                    ┌───────────────┼───────────────┐
                    ▼               ▼               ▼
              ┌──────────┐   ┌───────────┐   ┌──────────────┐
              │  OpenAI  │   │  Serper   │   │  Maps APIs   │
              │          │   │  search   │   │ Naver·Tmap·  │
              └──────────┘   └───────────┘   │ Kakao·OSM    │
                                             └──────────────┘

              ┌────────────────────────────────┐
              │  scheduler_worker.py           │  ← separate process
              │  APScheduler                   │     (never scaled past 1)
              │  · every 5 min: meeting prep   │
              │  · every 5 min: recovery check │
              │  · 00:00 daily compression     │
              │  · 02:00 nightly distillation  │
              └────────────────────────────────┘
```

**Why the scheduler is a separate process.** Running APScheduler inside the API server means every additional API worker duplicates every job. Splitting it out lets the API layer scale horizontally while jobs stay singleton, and lets the API restart without disturbing the schedule.

In production the API (`serve.py`), the worker, and the web app run as three services on Railway.

---

## Engineering Highlights

These are the decisions worth reading the code for.

### Two lanes for the LLM

A process-wide cap on concurrent OpenAI calls (20 by default) is split into two semaphores: background distillation gets one fifth, interactive calls get the rest. A burst of nightly distillation can never starve a user who is waiting for a schedule to be parsed. An interactive call waits at most `OPENAI_QUEUE_WAIT_SEC` (8 s) for a slot, then returns 503 with `Retry-After` instead of hanging.

### Load shedding at the innermost layer

`InFlightLimitMiddleware` caps requests in progress (200 by default) and answers the rest with an immediate 503. It sits innermost, behind `BodySizeLimitMiddleware`, which only passes a request inward once its body has fully arrived. Placed outermost, 200 clients that open a POST and never send the body would hold every slot; that failure was reproduced before the order was fixed.

### Dates are computed, not inferred

Models miscount weekdays. Dates in prompts carry their Korean weekday (`format_date`), and relative expressions in notes and reflections ("next Wednesday") get the actual M/D appended by `annotate_relative_dates` before the model sees them. A follow-up deadline is copied, not calculated.

### Retry with a dependency-free fallback

`app/core/retry.py` builds exponential-backoff decorators on `tenacity` — but if `tenacity` is not installed, it falls back to an equivalent hand-rolled implementation and logs the substitution. The retryable exception sets are resolved lazily, so the module imports cleanly even when `openai` or `httpx` are absent.

### Unbounded query defense

Every array-returning repository method applies a hard limit (default 200). Hitting the ceiling emits a warning with the `user_id` and query parameters, so silent truncation surfaces in logs instead of becoming a bug report months later.

### Correlation IDs via contextvars

`RequestIDMiddleware` issues an ID per request and propagates it through `ContextVar`, which is async-task-safe in a way thread-locals are not. A logging filter injects it into every record automatically, so log lines from concurrent requests remain attributable without threading the ID through function signatures.

### Log volume as a cost decision

In production, `LOG_ALL_REQUESTS=false` suppresses successful requests and logs only 4xx/5xx and slow responses, with the level chosen by status code and duration. Startup validation warns if this is left enabled in `prod`.

### Mobility Engine: three APIs, one answer

Walking, transit, and driving times are fetched in parallel from Tmap and Naver, then ordered by a learned preference: if 7 of your last 10 choices used the same mode, that mode is promoted to the top regardless of duration. Geocoding cascades across Kakao (business-name search), Naver (road addresses), and Nominatim.

### Caching the expensive edges

Serper search results are held in a `TTLCache` — 30 minutes for locations, 60 for people — which cuts both the search bill and the downstream OpenAI calls that would have consumed the results. JWKS public keys are cached for the process lifetime after first fetch. Tmap travel times are stored in a shared `travel_time_cache` table keyed by the coordinate pair rounded to four decimals (about 11 m), so the same trip is never asked twice. Routes that start from the device's current position skip this cache.

---

## Security Design

Security here is layered deliberately, and the code is annotated to say so.

### IDOR defense as a type-level constraint

Every repository method takes `user_id` as a **keyword-only** argument — it cannot be omitted or accidentally positioned wrong:

```python
async def update(self, *, user_id: str, schedule_id: str, data: dict) -> int:
    res = (await self._db.table(self._TABLE)
        .update(data)
        .eq("id", schedule_id)
        .eq("user_id", user_id)      # ownership is part of the query, not a check around it
        .execute())
    return len(res.data) if res.data else 0   # 0 rows = not found OR not yours
```

Mutations return affected row counts rather than booleans, so "the record belongs to someone else" is indistinguishable from "the record does not exist" at the API boundary — no existence oracle.

Bulk operations get explicit treatment. `bulk_resequence` cannot chain `.eq()` onto an upsert, so it **pre-verifies ownership of every ID in the payload**, rejects the request with 403 if any ID fails, and still writes `user_id` into each row as a second line of defense.

### JWT verification across two Supabase generations

Supabase issues ES256 tokens on newer projects and HS256 on older ones. `_decode_jwt` reads the header, dispatches accordingly — JWKS public key for ES256, shared secret for HS256 — and in both branches passes an explicit `algorithms=[...]` allowlist. That allowlist is what makes `alg=none` and HS/ES confusion attacks structurally impossible rather than incidentally absent.

### Fail-closed configuration

`DEV_MODE` bypasses authentication entirely, which is useful locally and catastrophic in production. A Pydantic `model_validator` **refuses to start the application** if `APP_ENV=prod` and `DEV_MODE=true`, or if the JWT secret is missing in prod. The dangerous configuration cannot boot.

### Rate limiting that degrades honestly

Redis mode executes a Lua script against a sorted set, making the sliding window atomic across workers. Without `REDIS_URL`, an in-memory deque implementation takes over — correct for a single worker, and it says so: the limiter detects multi-worker environments via `WEB_CONCURRENCY` and warns that its counters are not shared.

### Error responses reveal nothing

Every router logs exceptions with `logger.exception()` server-side and returns a fixed message to the client. No stack traces, no schema names, no internal paths.

### Prompt injection containment

User input reaches the LLM in the *user* message, never concatenated into the system prompt. All context retrieval is scoped by `user_id`, so one user's input cannot enter another user's context. A user can pollute their own LTM within the allowed schema — which is a self-inflicted quality problem, not a boundary violation.

### The database trusts only the backend

The web app uses Supabase for sign-in only; it never queries tables. A migration revokes every privilege the client roles (`anon`, `authenticated`) held on the public schema — tables, sequences, functions, and default privileges for objects created later. New tables also enable RLS with no policies. `supabase/tests/client_grants_check.sql` lists any grant that slips back in; zero rows means pass.

### Ownership enforced by foreign keys

User tables reference `auth.users` with `ON DELETE CASCADE`; a migration added the constraint to the four older tables that lacked it. Deleting an account (`DELETE /api/users/me`) removes that user's rows with it, and a token that outlives its account can no longer recreate orphaned rows.

### Per-user cost limits

The middleware limiter counts by IP, which one account can get around by switching networks. Calls that cost money (OpenAI, Tmap) are limited again after authentication, per verified `user_id`, both per minute and per day.

### Smaller surfaces

- The web app sends `frame-ancestors 'none'`, `X-Frame-Options: DENY`, HSTS, and `Referrer-Policy: strict-origin-when-cross-origin`.
- Request bodies and free-text fields have length limits.
- Logging out removes the browser's push subscription.
- The device's GPS position is used only for the Tmap request; it is not stored or logged.

---

## Testing

```bash
# Backend — settings must exist, but placeholder values are enough
cd backend
OPENAI_API_KEY=test SUPABASE_URL=https://example.supabase.co SUPABASE_KEY=test pytest
# 226 passed

# Frontend — pure functions, Node's built-in test runner
cd frontend
node --test lib/*.test.mjs
# 13 passed
```

| Area | Suites |
|---|---|
| Auth & access | `test_auth.py` (JWT branches with an isolated fixed secret) · `test_repository_idor.py` · `test_security_hardening.py` · `test_account_delete.py` · `test_config.py` |
| Memory | `test_ltm_distill.py` (delta merge, follow-up resolution, person matching) · `test_graph_evidence.py` |
| Nudges | `test_meeting_prep.py` · `test_recovery_nudge.py` · `test_nudge_history.py` · `test_user_settings.py` |
| Load | `test_capacity.py` (in-flight cap, OpenAI lanes, Redis recovery, timeouts) |
| Flows & utilities | `test_schedule_flows.py` · `test_insight_place.py` · `test_travel_cache.py` · `test_weekly_report.py` · `test_time_utils.py` |
| Frontend | `lib/columns` (overlapping timeline columns) · `lib/nudge` · `lib/report` |

The IDOR suite is the interesting one: rather than mocking return values, it captures the *call log* of the query builder, which means a regression that drops an `.eq("user_id", ...)` fails the test even if the function still returns plausible data.

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | Next.js 16.4 (App Router), React 19.2, TypeScript, Tailwind CSS v4 |
| **State / data** | TanStack Query v5, React Context |
| **Interaction** | dnd-kit (resequence board), Naver Maps JS SDK |
| **UI** | lucide-react icons, Pretendard, next-themes (light / dark) |
| **Backend** | FastAPI, async-native throughout, Pydantic v2 + pydantic-settings |
| **Database & Auth** | Supabase (PostgreSQL, Auth with ES256/HS256 JWT), SQL migrations in `supabase/` |
| **AI** | OpenAI API, model configurable via `AI_MODEL` |
| **Jobs** | APScheduler in a dedicated worker process |
| **Rate limiting** | Redis (Lua sliding window) with in-memory fallback |
| **External APIs** | Serper (search), Naver Maps, Tmap, Kakao Local, Nominatim, Google Calendar (disabled) |
| **Push** | Web Push (VAPID) with service worker |
| **Hosting** | Railway (API · worker · web) |

---

## Project Structure

```
backend/
├── app/
│   ├── core/
│   │   ├── auth.py           # JWT verification, ES256/HS256 dispatch, DEV_MODE
│   │   ├── config.py         # Settings + fail-closed prod validation
│   │   ├── limits.py         # Per-user minute / daily limits on paid calls
│   │   ├── middleware.py     # Request ID · logging · rate limiter · body size · in-flight cap
│   │   ├── retry.py          # Exponential backoff, tenacity with fallback
│   │   ├── scheduler.py      # Jobs: meeting prep, recovery, daily compression, nightly distill
│   │   ├── state.py          # Client lifespan management
│   │   └── weekly_report.py  # Weekly happiness aggregation
│   ├── db/repository.py      # All DB access — IDOR defense lives here
│   ├── models/schemas.py     # Pydantic request/response models
│   ├── routers/              # schedules · resequence · nudges · reports · graph ·
│   │                         # push · navigation · calendar_sync · cron · users
│   ├── services/
│   │   ├── ai.py             # Prompts, parsing, Ghost Distillation, LTM merge
│   │   ├── context.py        # LTM / history / search retrieval, person matching
│   │   ├── graph.py          # Knowledge graph projection and evidence text
│   │   ├── mobility_engine.py# Triple-API orchestration
│   │   └── push.py           # Web Push delivery
│   └── utils/time.py         # Weekdays and relative dates for prompts
├── scheduler_worker.py       # Standalone APScheduler process
├── serve.py                  # Production entry point (uvicorn settings)
├── tests/                    # 226 tests
└── main.py

frontend/
├── app/
│   ├── (app)/                # Home · calendar · graph · happiness · resequence · settings
│   └── (auth)/               # Login · signup
├── components/
│   ├── home/                 # DayRibbon · NudgePanel · TodayScore
│   ├── calendar/             # DayTimeline · GhostCard (AI suggestion) · QuickAdd
│   ├── graph/                # GraphLanes · GraphTable · GraphDetail
│   ├── resequence/ResequenceBoard.tsx  # dnd-kit ideal-day board
│   ├── ui/                   # Button · Toggle · Segmented · RatingInput · SatDot
│   └── NaverMap.tsx · MobilityCard.tsx · ScheduleModal.tsx
├── hooks/                    # useSchedule · useNudges · useGraph · useUserSettings · ...
├── lib/                      # authFetch (Bearer token) · columns · nudge · report (+ tests)
└── contexts/

supabase/
├── migrations/               # Graph, settings, travel cache, grants, FKs, indexes
└── tests/                    # SQL checks: client grants, graph evidence

docs/engineering-guidelines.md # Working agreement for AI-assisted development
```

---

## Running Locally

```bash
# Backend
cd backend
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # fill in your own keys
uvicorn main:app --reload   # production: python serve.py

# Scheduler (separate terminal — run exactly one instance)
python scheduler_worker.py

# Frontend
cd frontend
npm install
cp .env.local.example .env.local
npm run dev
```

Requires a Supabase project. The base tables (`schedules`, `user_ltm`, `user_glossary`, `nudges`, `push_subscriptions`, `transport_logs`, `happiness_reports`, `reflection_deltas`, `user_google_tokens`) predate the migration folder and must be created by hand. Everything since — `graph_nodes`, `graph_edges`, `user_settings`, `travel_time_cache`, privileges, foreign keys, indexes — is in `supabase/migrations/`.

Note the deliberate split between the two example env files: `backend/.env.example` is server-only and never read by Next.js, while `frontend/.env.local.example` holds `NEXT_PUBLIC_*` values that ship to the browser by design and must be restricted by domain in their respective consoles. The Naver client ID in each file is a **different credential** — the backend pair authenticates server-side REST geocoding, the frontend one loads the map SDK.

---

## Known Limitations

Stated plainly, because a showcase that hides its gaps is less useful than one that names them.

| Area | Status |
|---|---|
| **Per-user isolation** | Client roles have no privileges on the app's tables, so there is no direct client path to protect. Isolation between users is enforced in the backend (`user_id` in every query), which uses the service-role key; RLS policies are not used |
| **Load testing** | Measured on a local harness with a fake database and fake OpenAI, not in production. The first limits are external quotas (email sending, Tmap free tier, OpenAI concurrency), not the API server |
| **Scaling out** | The API runs as one process. LTM merges are read-merge-write in application code, which two processes could interleave; the merge has to move into a database function before a second API process is added |
| **Test coverage** | 226 backend and 13 frontend unit tests. No browser end-to-end tests and no CI |
| **Mobile** | An iPhone app (Expo) is in development on a separate branch and is not part of this snapshot |
| **External calendars** | Read-only Google Calendar import is implemented but disabled in production. Its OAuth callback is not yet bound to the session that started the flow; that must change before it is turned on |
| **Schema** | The base tables predate `supabase/migrations/`, so a fresh project cannot be built from migrations alone |

---

<div align="center">

**"Google Calendar on day 3,650 is the same tool it was on day one. SYNC is not."**

</div>

---
---

<a name="korean"></a>

<div align="center">

# SYNC — 한국어

**쓸수록 나를 아는 캘린더**

사용자의 행동 데이터를 장기 기억으로 증류하고, 이후 모든 추천에 다시 주입하는 AI Life OS.

[English](#english) · **한국어**

</div>

---

> [!NOTE]
> **본 저장소는 코드 쇼케이스입니다.**
> SYNC 코드베이스에서 아키텍처와 엔지니어링 판단을 보여주는 부분을 선별해 공개했습니다. 환경 파일, 배포 설정, 작업 중인 브랜치는 제외되어 있어 자체 키와 Supabase 프로젝트 없이는 그대로 실행되지 않습니다.
> 2026년 11월 말 main 브랜치 기준입니다.

> [!IMPORTANT]
> **개인정보 때문에 2026-12-12에 저장소를 새로 만들었습니다.**
> 첫 스냅샷(2026년 8월)의 파일 하나에 개인정보가 들어 있었습니다. 이를 완전히 지우려고 기존 저장소를 삭제하고 같은 이름으로 다시 만들었습니다. 커밋 이력은 그 파일만 빼고 다시 썼으며, 나머지 코드와 문서는 그대로입니다.

---

## 목차

- [SYNC가 하는 일](#sync가-하는-일)
- [Ghost Distillation 엔진](#ghost-distillation-엔진)
- [아키텍처](#아키텍처)
- [엔지니어링 하이라이트](#엔지니어링-하이라이트)
- [보안 설계](#보안-설계)
- [테스트](#테스트)
- [기술 스택](#기술-스택)
- [프로젝트 구조](#프로젝트-구조)
- [로컬 실행](#로컬-실행)
- [알려진 한계](#알려진-한계)

---

## SYNC가 하는 일

Google Calendar는 10년을 써도 첫날과 같은 도구입니다. 저장할 뿐 학습하지 않습니다.

SYNC는 반대 전제 위에 있습니다. **모든 상호작용이 다음 추천을 더 낫게 만들어야 한다.** 일정을 입력하거나, 완료를 체크하거나, 별점을 남기거나, 하루를 이상적인 형태로 재배치할 때마다 그 신호가 백그라운드에서 장기 기억(LTM)으로 증류되고 이후 모든 AI 호출의 시스템 프롬프트에 주입됩니다.

이 루프 위에 아래 기능들이 올라갑니다.

| 기능 | 동작 |
|---|---|
| **Ghost Block** | 어제 완료하지 못한 일정이 오늘 타임라인에 다시 나타납니다. 단순 복사가 아니라, LTM이 해당 카테고리의 고성과 시간대라고 기록한 시각에 배치됩니다 |
| **미팅 준비 넛지** | 미팅 10·15·30분 전(설정에서 선택)에 브리핑이 도착합니다. 상대에 대해 기억하는 것, 지난 만남의 별점과 회고, 아직 남은 후속 약속, 실시간 공개 정보를 한데 모읍니다 |
| **회복 넛지** | 쉬는 시간 없이 일정이 3건 이상 이어졌고 바로 뒤 15분이 비어 있으면, 캘린더에 15분 휴식을 넣고 이유를 알려 줍니다(설정에서 끌 수 있음) |
| **Reflection & Resequence** | 하루가 끝나면 실제 하루를 드래그해 이상적인 하루로 재배치합니다. 둘의 차이가 다시 LTM으로 증류되어, 모델 재학습 없이 사용자가 직접 가르치는 개인화가 누적됩니다 |
| **지식 그래프** | Graph 탭에서 지금까지 만난 사람, 다닌 장소, 한 활동, 시간대를 횟수와 평균 별점과 함께 봅니다 |

---

## Ghost Distillation 엔진

핵심 엔진입니다. 일정이 기록될 때마다 FastAPI `BackgroundTask`가 새 행동을 사용자의 LTM과 개인 약어 사전으로 압축하고, 밤에는 그날 하루를 한 번 더 증류합니다.

```mermaid
flowchart LR
    A[사용자 행동<br/>일정 · 별점 · 회고 · 재배치] --> B[FastAPI BackgroundTask<br/>+ 야간 잡]
    B --> C[증류 프롬프트<br/>+ 기존 LTM<br/>+ 기존 약어 사전]
    C --> D[LLM은 바뀐 것만<br/>돌려줌]
    D --> E[Pydantic 검증<br/>환각 방어]
    E --> M[코드가 병합<br/>중복 제거 · 끝난 후속 정리]
    M --> F[(user_ltm)]
    M --> G[(user_glossary)]
    A --> K[그래프 투영<br/>LLM 없음]
    K --> N[(graph_nodes · graph_edges)]
    F --> H[시스템 프롬프트 주입]
    G --> H
    N --> H
    H --> I[다음 추천]
    I -.누적.-> A
```

### 설계 판단 — LTM은 자연어가 아니라 코드로 저장한다

증류 프롬프트는 **자연어 서술을 명시적으로 금지**합니다.

```
금지:  "사용자는 저녁에 차를 마실 때 만족도가 높다"
허용:  {"cat": "업무", "time": "Morning", "score": "H", "note": "deep_work"}
```

모든 LTM 항목은 코드와 키워드로 구성된 dict이며, 코드의 의미는 사용자별 약어 사전이 관리합니다(`L_CAFE1`=장소, `A_RUN`=활동, `E_KJG`=인물). 이유는 둘입니다.

1. **토큰 경제성.** LTM은 매 호출마다 시스템 프롬프트에 주입됩니다. 자연어는 사용량에 비례해 늘어나 결국 컨텍스트 윈도우를 잠식하지만, 코드는 증가폭이 완만합니다.
2. **기계 판독성.** 코드는 필터링·집계·프로그래밍적 추론이 가능하지만, 자연어는 다시 LLM에게 읽히는 것 외에 할 수 있는 일이 없습니다.

약어 사전은 재생성이 아니라 재사용됩니다. 프롬프트가 기존 code 우선 사용을 지시하고 신규 개체에만 새 code를 만들게 하므로, 특정 인물이나 장소가 수개월의 기록에 걸쳐 안정된 식별자를 유지합니다.

### 뽑는 것은 모델, 합치는 것은 코드

모델은 기억을 다시 쓰지 않습니다. 이번 기록에서 새로 알게 되었거나 바뀐 것만 돌려주고, 저장된 LTM에 합치는 일은 `_merge_ltm`이 평범한 코드로 합니다. 중복은 버리고, 패턴은 키 단위로 갱신합니다. 모델이 한 번 틀려도 잘못된 사실이 하나 더해질 뿐, 이미 쌓인 기억을 고치거나 지우지는 못합니다. 항목을 버리는 것은 정해진 상한을 넘을 때의 병합 코드뿐이며, 오래된 것부터 버립니다.

사람마다 따로 기억합니다. 역할, 소속, 관계, 그리고 30자 이내의 짧은 사실들입니다. 그 사람에게 하기로 한 일은 `후속:`을 붙여 저장해 두었다가 다음 미팅 브리핑에서 다시 알려 줍니다. 나중 기록에 끝났다는 말이 있으면 모델이 그 후속을 `resolved`로 돌려주고, 병합 코드가 글자까지 같은 항목만 지웁니다. `find_person`은 "김대표"와 "알파벤처스 김대표"를, 덧붙은 말이 그 사람의 기록된 소속일 때만 같은 사람으로 봅니다.

### 근거 층 — LTM 옆의 지식 그래프

LTM이 "대체로 이렇다"를 담는다면, 그래프는 "실제로 몇 번이었다"를 담습니다. 일정 하나하나를 LLM 없이 사건·인물·장소·카테고리·시간대 노드로 투영합니다. 횟수와 평균 별점은 원본 `schedules` 행에서 계산해 근거 블록으로 모델에 넘기므로, 브리핑은 짐작 대신 "미팅 3회, 평균 2.7점"처럼 말합니다. Graph 탭도 같은 테이블을 읽습니다.

### 환각 방어

LLM 출력을 그대로 신뢰하지 않습니다. `_DistillResult`, `_AISuggestionItem` 같은 Pydantic 모델이 DB에 닿기 전에 모든 응답을 검증하고, 형식이 깨진 응답은 저장 대신 로그를 남기고 스킵합니다. LTM과 약어 사전 쓰기는 독립적으로 시도되어, 한쪽 실패가 다른 쪽을 버리지 않습니다.

```python
ltm_res, glossary_res = await asyncio.gather(
    repo.get_user_ltm(user_id=user_id),
    repo.get_user_glossary(user_id=user_id),
    return_exceptions=True,   # 전체 실패보다 부분 성공이 낫다
)
```

---

## 아키텍처

```
┌─────────────────┐        ┌──────────────────┐        ┌──────────────┐
│  Next.js 16     │  JWT   │   FastAPI        │        │  Supabase    │
│  App Router     │───────▶│   async native   │───────▶│  PostgreSQL  │
│  React 19       │        │                  │        │  + Auth      │
└─────────────────┘        └──────────────────┘        └──────────────┘
                                    │
                    ┌───────────────┼───────────────┐
                    ▼               ▼               ▼
              ┌──────────┐   ┌───────────┐   ┌──────────────┐
              │  OpenAI  │   │  Serper   │   │  지도 API    │
              │          │   │  검색     │   │ 네이버·티맵· │
              └──────────┘   └───────────┘   │ 카카오·OSM   │
                                             └──────────────┘

              ┌────────────────────────────┐
              │  scheduler_worker.py       │  ← 독립 프로세스
              │  APScheduler               │     (항상 1개만 실행)
              │  · 5분마다 미팅 준비 넛지  │
              │  · 5분마다 회복 넛지       │
              │  · 자정 일일 압축          │
              │  · 새벽 2시 야간 증류      │
              └────────────────────────────┘
```

**스케줄러를 분리한 이유.** APScheduler를 API 서버 안에서 돌리면 API 워커를 늘릴 때마다 모든 잡이 중복 실행됩니다. 분리하면 API는 수평 확장하면서 잡은 단일 인스턴스로 유지되고, API를 재시작해도 스케줄이 흔들리지 않습니다.

운영에서는 API(`serve.py`), 워커, 웹이 Railway의 서비스 3개로 따로 돌아갑니다.

---

## 엔지니어링 하이라이트

코드를 열어볼 가치가 있는 지점들입니다.

### LLM 호출을 두 칸으로 나눈다

프로세스 전체의 OpenAI 동시 호출 상한(기본 20)을 세마포어 두 개로 나눕니다. 백그라운드 증류가 5분의 1을, 사용자가 기다리는 대화형 호출이 나머지를 씁니다. 그래서 야간 증류가 몰려도 일정 입력을 기다리는 사용자의 자리를 빼앗지 못합니다. 대화형 호출은 자리를 최대 `OPENAI_QUEUE_WAIT_SEC`(8초)만 기다리고, 그래도 없으면 멈춰 있지 않고 503과 `Retry-After`를 돌려줍니다.

### 과부하는 가장 안쪽에서 덜어낸다

`InFlightLimitMiddleware`는 처리 중인 요청 수(기본 200)를 넘는 요청에 바로 503을 돌려줍니다. 이 미들웨어는 가장 안쪽, `BodySizeLimitMiddleware` 뒤에 있습니다. 앞의 미들웨어가 본문을 끝까지 받은 요청만 안으로 넘기기 때문입니다. 바깥에 두면 POST를 열어 놓고 본문을 보내지 않는 연결 200개가 자리를 전부 차지합니다. 순서를 바꾸기 전에 이 장애를 실제로 재현해 확인했습니다.

### 날짜는 모델이 세지 않고 코드가 계산한다

모델은 요일을 자주 틀리게 셉니다. 프롬프트의 날짜에는 한글 요일을 붙이고(`format_date`), 메모와 회고 속 "다음 주 수요일" 같은 표현 뒤에는 `annotate_relative_dates`가 실제 M/D를 붙인 뒤 모델에 넘깁니다. 후속 기한은 계산하지 않고 그대로 옮겨 적게 합니다.

### 의존성 없이도 동작하는 재시도

`app/core/retry.py`는 `tenacity` 기반 지수 백오프 데코레이터를 만들되, 미설치 시 동등한 자체 구현으로 폴백하고 그 사실을 로그로 남깁니다. 재시도 대상 예외도 지연 해석하므로 `openai`나 `httpx`가 없어도 모듈 임포트가 깨지지 않습니다.

### Unbounded Query 방어

배열을 반환하는 모든 repository 메서드에 하드 상한(기본 200)이 걸려 있습니다. 상한에 도달하면 `user_id`와 쿼리 조건을 담은 경고를 남기므로, 조용한 잘림이 몇 달 뒤 버그 리포트가 되는 대신 로그에 먼저 드러납니다.

### contextvars 기반 Correlation ID

`RequestIDMiddleware`가 요청마다 ID를 발급하고 `ContextVar`로 전파합니다. thread-local과 달리 비동기 태스크 단위로 안전합니다. 로깅 필터가 모든 레코드에 자동 주입하므로, 함수 시그니처마다 ID를 넘기지 않아도 동시 요청의 로그가 섞이지 않습니다.

### 로그 볼륨을 비용 결정으로 취급

프로덕션에서 `LOG_ALL_REQUESTS=false`면 정상 요청 로그를 생략하고 4xx/5xx와 느린 응답만 기록하며, 레벨은 상태 코드와 소요 시간으로 결정됩니다. `prod`에서 이 값이 켜져 있으면 기동 시 경고합니다.

### Mobility Engine — 세 API, 하나의 답

도보·대중교통·자차 소요 시간을 티맵과 네이버에서 병렬로 가져온 뒤, 학습된 선호로 정렬합니다. 최근 10건 중 7건 이상이 같은 수단이면 소요 시간과 무관하게 그 수단이 최상단으로 승격됩니다. 지오코딩은 카카오(상호명 검색) → 네이버(도로명 주소) → Nominatim 순으로 계단식 폴백합니다.

### 비싼 경계에 캐시

Serper 검색 결과는 `TTLCache`에 보관됩니다(장소 30분, 인물 60분). 검색 비용과 그 결과를 소비했을 OpenAI 호출을 동시에 줄입니다. JWKS 공개키는 최초 조회 후 프로세스 수명 동안 캐시됩니다. 티맵 이동 시간은 좌표 쌍을 소수 넷째 자리(약 11m)로 반올림한 키로 공용 `travel_time_cache` 테이블에 저장해, 같은 경로를 두 번 묻지 않습니다. 기기의 현재 위치에서 출발하는 경로는 이 캐시를 쓰지 않습니다.

---

## 보안 설계

의도적으로 계층화했고, 코드에도 그 의도를 주석으로 남겼습니다.

### IDOR 방어를 타입 레벨 제약으로

모든 repository 메서드가 `user_id`를 **keyword-only** 인자로 받습니다. 누락하거나 위치를 잘못 넘길 수 없습니다.

```python
async def update(self, *, user_id: str, schedule_id: str, data: dict) -> int:
    res = (await self._db.table(self._TABLE)
        .update(data)
        .eq("id", schedule_id)
        .eq("user_id", user_id)      # 소유권 검사를 감싸는 게 아니라 쿼리의 일부
        .execute())
    return len(res.data) if res.data else 0   # 0행 = 없음 또는 타인 소유
```

변경 계열 메서드는 불리언이 아니라 실제 영향 행 수를 반환합니다. 그래서 API 경계에서 "타인 소유"와 "존재하지 않음"이 구분되지 않습니다 — 존재 여부를 알려주는 오라클이 생기지 않습니다.

벌크 연산은 별도로 다룹니다. `bulk_resequence`는 upsert에 `.eq()`를 체이닝할 수 없으므로 **payload의 모든 id에 대해 소유권을 사전 검증**하고, 하나라도 실패하면 403으로 거부하며, 그럼에도 각 행에 `user_id`를 함께 써서 이중 방어를 겁니다.

### 두 세대의 Supabase를 아우르는 JWT 검증

Supabase는 신규 프로젝트에 ES256, 구형에 HS256 토큰을 발급합니다. `_decode_jwt`는 헤더를 읽어 분기하고(ES256은 JWKS 공개키, HS256은 공유 시크릿), 두 경로 모두 `algorithms=[...]` 허용 목록을 명시합니다. 이 허용 목록이 `alg=none` 우회와 HS/ES 혼동 공격을 우연이 아니라 구조적으로 불가능하게 만듭니다.

### Fail-closed 설정

`DEV_MODE`는 인증을 통째로 우회합니다. 로컬에서는 유용하고 프로덕션에서는 치명적입니다. Pydantic `model_validator`가 `APP_ENV=prod`인데 `DEV_MODE=true`이거나 prod에서 JWT 시크릿이 비어 있으면 **애플리케이션 기동 자체를 거부**합니다. 위험한 설정은 부팅되지 않습니다.

### 정직하게 degrade하는 레이트 리밋

Redis 모드는 sorted set에 Lua 스크립트를 실행해 슬라이딩 윈도우를 워커 간 원자적으로 처리합니다. `REDIS_URL`이 없으면 인메모리 deque 구현이 대신하며 — 단일 워커에서는 정확하고, 그 사실을 숨기지 않습니다. `WEB_CONCURRENCY`로 다중 워커 환경을 감지하면 카운터가 공유되지 않는다고 경고합니다.

### 아무것도 노출하지 않는 에러 응답

모든 라우터가 예외를 `logger.exception()`으로 서버 로그에만 남기고 클라이언트에는 고정 메시지를 반환합니다. 스택트레이스도, 스키마명도, 내부 경로도 나가지 않습니다.

### 프롬프트 인젝션 격리

사용자 입력은 시스템 프롬프트에 연결되지 않고 user 메시지로만 전달됩니다. 모든 컨텍스트 조회가 `user_id`로 스코프되므로 한 사용자의 입력이 다른 사용자의 컨텍스트로 넘어가는 경로가 없습니다. 허용된 스키마 안에서 자기 LTM을 오염시키는 것은 가능하지만, 이는 자초한 품질 문제이지 경계 침해가 아닙니다.

### DB는 백엔드만 믿는다

웹은 Supabase를 로그인에만 쓰고 테이블을 직접 읽지 않습니다. 마이그레이션 하나가 클라이언트 역할(`anon`, `authenticated`)이 public 스키마에 가진 권한을 모두 회수합니다. 테이블, 시퀀스, 함수, 그리고 나중에 만들 객체의 기본 권한까지입니다. 새 테이블은 정책 없이 RLS만 켭니다. `supabase/tests/client_grants_check.sql`은 다시 생긴 권한을 나열하며, 0행이면 통과입니다.

### 소유권은 외래 키로 묶는다

사용자 테이블은 `auth.users`를 `ON DELETE CASCADE`로 참조합니다. 이 제약이 없던 옛 테이블 4개에는 마이그레이션으로 추가했습니다. 계정을 지우면(`DELETE /api/users/me`) 그 사용자의 행도 함께 지워지고, 계정보다 오래 남은 토큰으로 주인 없는 행을 다시 만들 수도 없습니다.

### 사용자 단위 비용 한도

미들웨어 레이트 리밋은 IP 기준이라, 계정 하나로 네트워크를 바꿔 가며 부르면 피할 수 있습니다. 그래서 돈이 드는 호출(OpenAI, 티맵)은 인증 뒤에 검증된 `user_id` 기준으로 분당·일일 한도를 한 번 더 겁니다.

### 작은 노출면 줄이기

- 웹은 `frame-ancestors 'none'`, `X-Frame-Options: DENY`, HSTS, `Referrer-Policy: strict-origin-when-cross-origin`을 보냅니다.
- 요청 본문과 자유 입력 칸에는 길이 제한이 있습니다.
- 로그아웃하면 그 브라우저의 푸시 구독을 해제합니다.
- 기기의 GPS 좌표는 티맵 요청에만 쓰고 저장하거나 로그에 남기지 않습니다.

---

## 테스트

```bash
# 백엔드 — 설정값은 있어야 하지만 아무 값이나 넣어도 됩니다
cd backend
OPENAI_API_KEY=test SUPABASE_URL=https://example.supabase.co SUPABASE_KEY=test pytest
# 226 passed

# 프론트엔드 — 순수 함수, Node 내장 테스트 러너
cd frontend
node --test lib/*.test.mjs
# 13 passed
```

| 영역 | 스위트 |
|---|---|
| 인증·접근 | `test_auth.py`(테스트 전용 고정 시크릿으로 JWT 분기 검증) · `test_repository_idor.py` · `test_security_hardening.py` · `test_account_delete.py` · `test_config.py` |
| 기억 | `test_ltm_distill.py`(델타 병합, 끝난 후속 정리, 같은 인물 판정) · `test_graph_evidence.py` |
| 넛지 | `test_meeting_prep.py` · `test_recovery_nudge.py` · `test_nudge_history.py` · `test_user_settings.py` |
| 부하 | `test_capacity.py`(처리 중 요청 상한, OpenAI 칸, Redis 복구, 타임아웃) |
| 흐름·유틸 | `test_schedule_flows.py` · `test_insight_place.py` · `test_travel_cache.py` · `test_weekly_report.py` · `test_time_utils.py` |
| 프론트엔드 | `lib/columns`(겹치는 일정의 열 배치) · `lib/nudge` · `lib/report` |

IDOR 스위트가 특히 볼 만합니다. 반환값을 모킹하는 대신 쿼리 빌더의 **호출 로그**를 캡처하므로, `.eq("user_id", ...)`가 빠지는 회귀는 함수가 그럴듯한 데이터를 계속 반환하더라도 테스트에서 잡힙니다.

---

## 기술 스택

| 계층 | 사용 기술 |
|---|---|
| **프론트엔드** | Next.js 16.4 (App Router), React 19.2, TypeScript, Tailwind CSS v4 |
| **상태 / 데이터** | TanStack Query v5, React Context |
| **인터랙션** | dnd-kit (재배치 보드), 네이버 지도 JS SDK |
| **UI** | lucide-react 아이콘, Pretendard, next-themes (라이트 / 다크) |
| **백엔드** | FastAPI, 전 구간 비동기, Pydantic v2 + pydantic-settings |
| **DB / 인증** | Supabase (PostgreSQL, ES256/HS256 JWT 기반 Auth), `supabase/`의 SQL 마이그레이션 |
| **AI** | OpenAI API, 모델은 `AI_MODEL`로 교체 가능 |
| **배치** | 전용 워커 프로세스의 APScheduler |
| **레이트 리밋** | Redis(Lua 슬라이딩 윈도우) + 인메모리 폴백 |
| **외부 API** | Serper(검색), 네이버 지도, 티맵, 카카오 로컬, Nominatim, Google Calendar(꺼 둠) |
| **푸시** | Web Push (VAPID) + 서비스 워커 |
| **호스팅** | Railway (API · 워커 · 웹) |

---

## 프로젝트 구조

```
backend/
├── app/
│   ├── core/
│   │   ├── auth.py           # JWT 검증, ES256/HS256 분기, DEV_MODE
│   │   ├── config.py         # Settings + prod fail-closed 검증
│   │   ├── limits.py         # 돈이 드는 호출의 사용자별 분당·일일 한도
│   │   ├── middleware.py     # Request ID · 로깅 · 레이트 리미터 · 본문 크기 · 처리 중 요청 상한
│   │   ├── retry.py          # 지수 백오프, tenacity + 폴백 구현
│   │   ├── scheduler.py      # 잡: 미팅 준비, 회복, 자정 압축, 야간 증류
│   │   ├── state.py          # 클라이언트 lifespan 관리
│   │   └── weekly_report.py  # 주간 행복도 집계
│   ├── db/repository.py      # 모든 DB 접근 — IDOR 방어가 여기 있음
│   ├── models/schemas.py     # Pydantic 요청/응답 모델
│   ├── routers/              # schedules · resequence · nudges · reports · graph ·
│   │                         # push · navigation · calendar_sync · cron · users
│   ├── services/
│   │   ├── ai.py             # 프롬프트, 파싱, Ghost Distillation, LTM 병합
│   │   ├── context.py        # LTM / 히스토리 / 검색 수집, 같은 인물 판정
│   │   ├── graph.py          # 지식 그래프 투영과 근거 텍스트
│   │   ├── mobility_engine.py# 3중 API 오케스트레이션
│   │   └── push.py           # Web Push 발송
│   └── utils/time.py         # 프롬프트용 요일·상대 날짜 계산
├── scheduler_worker.py       # 독립 APScheduler 프로세스
├── serve.py                  # 운영 실행 진입점 (uvicorn 설정)
├── tests/                    # 테스트 226개
└── main.py

frontend/
├── app/
│   ├── (app)/                # 홈 · 캘린더 · 그래프 · 행복도 · 재배치 · 설정
│   └── (auth)/               # 로그인 · 회원가입
├── components/
│   ├── home/                 # DayRibbon · NudgePanel · TodayScore
│   ├── calendar/             # DayTimeline · GhostCard(AI 제안) · QuickAdd
│   ├── graph/                # GraphLanes · GraphTable · GraphDetail
│   ├── resequence/ResequenceBoard.tsx  # dnd-kit 이상적 하루 보드
│   ├── ui/                   # Button · Toggle · Segmented · RatingInput · SatDot
│   └── NaverMap.tsx · MobilityCard.tsx · ScheduleModal.tsx
├── hooks/                    # useSchedule · useNudges · useGraph · useUserSettings · ...
├── lib/                      # authFetch(Bearer 토큰) · columns · nudge · report (+ 테스트)
└── contexts/

supabase/
├── migrations/               # 그래프, 설정, 이동 시간 캐시, 권한, 외래 키, 인덱스
└── tests/                    # SQL 점검: 클라이언트 권한, 그래프 근거

docs/engineering-guidelines.md # AI 협업 개발 작업 규약
```

---

## 로컬 실행

```bash
# 백엔드
cd backend
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # 각자 발급받은 키로 채울 것
uvicorn main:app --reload   # 운영: python serve.py

# 스케줄러 (별도 터미널 — 반드시 1개만 실행)
python scheduler_worker.py

# 프론트엔드
cd frontend
npm install
cp .env.local.example .env.local
npm run dev
```

Supabase 프로젝트가 필요합니다. 기본 테이블(`schedules`, `user_ltm`, `user_glossary`, `nudges`, `push_subscriptions`, `transport_logs`, `happiness_reports`, `reflection_deltas`, `user_google_tokens`)은 마이그레이션 폴더보다 먼저 만들어져서 직접 만들어야 합니다. 그 뒤의 변경(`graph_nodes`, `graph_edges`, `user_settings`, `travel_time_cache`, 권한, 외래 키, 인덱스)은 모두 `supabase/migrations/`에 있습니다.

두 예시 환경 파일이 의도적으로 분리되어 있습니다. `backend/.env.example`은 서버 전용이며 Next.js가 읽지 않고, `frontend/.env.local.example`은 설계상 브라우저로 나가는 `NEXT_PUBLIC_*` 값을 담습니다(각 콘솔에서 도메인 제한 필수). 두 파일의 네이버 Client ID는 **서로 다른 크리덴셜**입니다 — 백엔드 쪽 ID/Secret 쌍은 서버사이드 REST 지오코딩용이고, 프론트엔드 쪽은 지도 SDK 로딩용입니다.

---

## 알려진 한계

숨기는 쇼케이스보다 명시하는 쇼케이스가 낫다고 판단해 그대로 적습니다.

| 영역 | 상태 |
|---|---|
| **사용자 간 격리** | 클라이언트 역할은 앱 테이블에 아무 권한이 없어, 막아야 할 클라이언트 직접 경로가 없습니다. 사용자 간 격리는 서비스 롤 키를 쓰는 백엔드가 모든 쿼리의 `user_id`로 지킵니다. RLS 정책은 쓰지 않습니다 |
| **부하 테스트** | 가짜 DB와 가짜 OpenAI를 끼운 로컬 하네스에서 측정했고, 운영 환경에서는 하지 않았습니다. 먼저 막히는 곳은 API 서버가 아니라 외부 한도(메일 발송, 티맵 무료 한도, OpenAI 동시 호출)입니다 |
| **수평 확장** | API는 프로세스 하나로 돕니다. LTM 병합은 애플리케이션 코드에서 읽고-합치고-쓰기 때문에 프로세스 두 개가 섞일 수 있습니다. API 프로세스를 늘리기 전에 병합을 DB 함수로 옮겨야 합니다 |
| **테스트 커버리지** | 백엔드 226개, 프론트엔드 단위 테스트 13개. 브라우저 E2E 테스트와 CI는 없습니다 |
| **모바일** | 아이폰 앱(Expo)을 별도 브랜치에서 만들고 있으며, 이 스냅샷에는 들어 있지 않습니다 |
| **외부 캘린더** | Google Calendar 읽기 전용 가져오기는 구현했지만 운영에서는 꺼 두었습니다. OAuth 콜백이 연동을 시작한 세션에 아직 묶여 있지 않아, 켜기 전에 고쳐야 합니다 |
| **스키마** | 기본 테이블이 `supabase/migrations/`보다 먼저 만들어져, 마이그레이션만으로는 새 프로젝트를 만들 수 없습니다 |

---

<div align="center">

**"Google Calendar는 10년을 써도 첫날과 같은 도구입니다. SYNC는 그렇지 않습니다."**

</div>
