<a name="english"></a>

<div align="center">

# SYNC

**A calendar that learns you**

An AI Life OS that distills your behavioral data into long-term memory and injects it back into every future recommendation.

[![Next.js](https://img.shields.io/badge/Next.js-16.2-000000?logo=nextdotjs&logoColor=white)](https://nextjs.org)
[![React](https://img.shields.io/badge/React-19.2-61DAFB?logo=react&logoColor=black)](https://react.dev)
[![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![Supabase](https://img.shields.io/badge/Supabase-Postgres_·_Auth-3ECF8E?logo=supabase&logoColor=white)](https://supabase.com)
[![OpenAI](https://img.shields.io/badge/OpenAI-API-412991?logo=openai&logoColor=white)](https://openai.com)
[![Tests](https://img.shields.io/badge/tests-17_passing-success)](#testing)

**English** · [한국어](#korean)

</div>

---

> [!NOTE]
> **This repository is a code showcase.**
> It is a curated snapshot of the SYNC codebase, published to demonstrate architecture and engineering decisions. Environment files, deployment configuration, and work-in-progress branches are excluded, so it will not run as-is without your own credentials and a Supabase project.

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

Three features sit on top of that loop.

| Feature | What it does |
|---|---|
| **Ghost Block** | Yesterday's unfinished items reappear on today's timeline — not as a copy, but placed at the hour your LTM says that category actually performs well |
| **Killer Nudge** | 15 minutes before a meeting, a briefing combining real-time public info about the other party with your past LTM notes on them |
| **Reflection & Resequence** | At day's end, drag your actual day into your ideal day. The delta between the two is distilled back into LTM — user-taught personalization without model retraining |

---

## Ghost Distillation

The core engine. Every schedule write triggers a FastAPI `BackgroundTask` that compresses new behavior into the user's LTM and personal glossary.

```mermaid
flowchart LR
    A[User action<br/>schedule · rating · resequence] --> B[FastAPI BackgroundTask]
    B --> C[Distillation prompt<br/>+ existing LTM<br/>+ existing glossary]
    C --> D[LLM]
    D --> E[Pydantic validation<br/>hallucination guard]
    E --> F[(user_ltm)]
    E --> G[(user_glossary)]
    F --> H[System prompt injection]
    G --> H
    H --> I[Next recommendation]
    I -.accumulates.-> A
```

### Design decision: LTM stores codes, never prose

The distillation prompt explicitly **forbids natural-language insights**:

```
Forbidden:  "The user reports high satisfaction when drinking tea in the evening"
Required:   {"loc": "L_KJG", "time": "Evening", "item": "tea", "score": "H"}
```

Every LTM entry is a dict of codes and keywords, backed by a per-user glossary that maps codes to meanings (`L_CAFE1` = a place, `A_RUN` = an activity, `E_KJG` = a person). Two reasons:

1. **Token economics.** LTM is injected into the system prompt on every call. Prose grows linearly with usage and would eventually dominate the context window; codes stay flat.
2. **Machine readability.** Codes can be filtered, counted, and reasoned over programmatically — prose can only be re-read by another LLM.

The glossary is reused rather than regenerated: the prompt instructs the model to prefer existing codes and mint new ones only for genuinely new entities, so a person or place keeps a stable identifier across months of history.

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

              ┌────────────────────────────┐
              │  scheduler_worker.py       │  ← separate process
              │  APScheduler               │     (never scaled past 1)
              │  · 00:00 daily compression │
              │  · 5-min nudge sweep       │
              └────────────────────────────┘
```

**Why the scheduler is a separate process.** Running APScheduler inside the API server means every additional API worker duplicates every job. Splitting it out lets the API layer scale horizontally while jobs stay singleton, and lets the API restart without disturbing the schedule.

---

## Engineering Highlights

These are the decisions worth reading the code for.

### Global concurrency ceiling on the LLM

A single `asyncio.Semaphore`, configured once at startup, caps concurrent OpenAI calls process-wide. Without it, a burst of background distillation tasks would open unbounded connections and hit rate limits at the provider rather than at the boundary you control.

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

Serper search results are held in a `TTLCache` — 30 minutes for locations, 60 for people — which cuts both the search bill and the downstream OpenAI calls that would have consumed the results. JWKS public keys are cached for the process lifetime after first fetch.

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

---

## Testing

```bash
cd backend && pytest
# 17 passed
```

| Suite | Covers |
|---|---|
| `test_auth.py` | JWT verification branches — valid, expired, bad signature, audience mismatch, malformed. Uses an isolated fixed secret so tests never depend on real credentials |
| `test_repository_idor.py` | A fake chainable query builder records every call, asserting that `user_id` filters actually reach the query on update, delete, bulk resequence, and push-subscription deletion |
| `test_time_utils.py` | Pure time parsing and formatting functions |

The IDOR suite is the interesting one: rather than mocking return values, it captures the *call log* of the query builder, which means a regression that drops an `.eq("user_id", ...)` fails the test even if the function still returns plausible data.

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | Next.js 16.2 (App Router), React 19.2, TypeScript, Tailwind CSS v4 |
| **State / data** | TanStack Query v5, React Context |
| **Interaction** | dnd-kit (resequence board), Recharts (happiness dashboard), Naver Maps JS SDK |
| **Backend** | FastAPI, async-native throughout, Pydantic v2 + pydantic-settings |
| **Database & Auth** | Supabase (PostgreSQL, Auth with ES256/HS256 JWT) |
| **AI** | OpenAI API, model configurable via settings |
| **Jobs** | APScheduler in a dedicated worker process |
| **Rate limiting** | Redis (Lua sliding window) with in-memory fallback |
| **External APIs** | Serper (search), Naver Maps, Tmap, Kakao Local, Nominatim |
| **Push** | Web Push (VAPID) with service worker |

---

## Project Structure

```
backend/
├── app/
│   ├── core/
│   │   ├── auth.py           # JWT verification, ES256/HS256 dispatch, DEV_MODE
│   │   ├── config.py         # Settings + fail-closed prod validation
│   │   ├── middleware.py     # Request ID · duration logging · rate limiter
│   │   ├── retry.py          # Exponential backoff, tenacity with fallback
│   │   ├── scheduler.py      # Job definitions (daily compression, nudge sweep)
│   │   ├── state.py          # Client lifespan management
│   │   └── weekly_report.py  # Weekly happiness aggregation
│   ├── db/repository.py      # All DB access — IDOR defense lives here
│   ├── models/schemas.py     # Pydantic request/response models
│   ├── routers/              # schedules · resequence · nudges · reports ·
│   │                         # push · navigation · cron · users
│   ├── services/
│   │   ├── ai.py             # Prompts, parsing, Ghost Distillation
│   │   ├── context.py        # LTM / history / real-time search retrieval
│   │   ├── mobility_engine.py# Triple-API orchestration
│   │   └── push.py           # Web Push delivery
│   └── utils/time.py
├── scheduler_worker.py       # Standalone APScheduler process
├── tests/                    # 17 tests
└── main.py

frontend/
├── app/
│   ├── (app)/                # Timeline · calendar · happiness · resequence
│   └── (auth)/               # Login · signup
├── components/
│   ├── GhostBlock.tsx        # Translucent AI suggestion block
│   ├── resequence/ResequenceBoard.tsx  # dnd-kit ideal-day board
│   ├── Timeline.tsx · TimelineRow.tsx
│   ├── WeeklyDashboard.tsx · HappinessGauge.tsx
│   └── NaverMap.tsx · MobilityCard.tsx
├── hooks/                    # useSchedule · useNudges · useMobility · ...
├── lib/authFetch.ts          # Bearer token injection wrapper
└── contexts/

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
uvicorn main:app --reload

# Scheduler (separate terminal — run exactly one instance)
python scheduler_worker.py

# Frontend
cd frontend
npm install
cp .env.local.example .env.local
npm run dev
```

Requires a Supabase project with the expected tables (`schedules`, `user_ltm`, `user_glossary`, `nudges`, `push_subscriptions`, `transport_logs`, `happiness_reports`).

Note the deliberate split between the two example env files: `backend/.env.example` is server-only and never read by Next.js, while `frontend/.env.local.example` holds `NEXT_PUBLIC_*` values that ship to the browser by design and must be restricted by domain in their respective consoles. The Naver client ID in each file is a **different credential** — the backend pair authenticates server-side REST geocoding, the frontend one loads the map SDK.

---

## Known Limitations

Stated plainly, because a showcase that hides its gaps is less useful than one that names them.

| Area | Status |
|---|---|
| **Row Level Security** | Not yet applied. The backend uses a service-role key that bypasses RLS, so application-layer `user_id` filtering is currently the only enforcement. RLS is planned as defense-in-depth for when a client-side data path is introduced |
| **Load testing** | Not performed. Concurrent-user behavior beyond development scale is unverified |
| **Test coverage** | 17 tests covering auth, IDOR, and time utilities. Services, routers, and the distillation pipeline are untested |
| **Mobile** | Desktop web only. PWA groundwork exists (service worker, Web Push) but no native client |
| **External calendars** | No Google Calendar or Outlook sync. OAuth scaffolding exists but two-way sync is unimplemented |
| **Hardcoded localhost** | Some redirect URLs and API bases still assume local development |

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

이 루프 위에 세 기능이 올라갑니다.

| 기능 | 동작 |
|---|---|
| **Ghost Block** | 어제 완료하지 못한 일정이 오늘 타임라인에 다시 나타납니다. 단순 복사가 아니라, LTM이 해당 카테고리의 고성과 시간대라고 기록한 시각에 배치됩니다 |
| **Killer Nudge** | 미팅 15분 전, 상대방의 실시간 공개 정보와 과거 LTM 메모를 결합한 브리핑이 도착합니다 |
| **Reflection & Resequence** | 하루가 끝나면 실제 하루를 드래그해 이상적인 하루로 재배치합니다. 둘의 차이가 다시 LTM으로 증류되어, 모델 재학습 없이 사용자가 직접 가르치는 개인화가 누적됩니다 |

---

## Ghost Distillation 엔진

핵심 엔진입니다. 일정이 기록될 때마다 FastAPI `BackgroundTask`가 새 행동을 사용자의 LTM과 개인 약어 사전으로 압축합니다.

```mermaid
flowchart LR
    A[사용자 행동<br/>일정 · 별점 · 재배치] --> B[FastAPI BackgroundTask]
    B --> C[증류 프롬프트<br/>+ 기존 LTM<br/>+ 기존 약어 사전]
    C --> D[LLM]
    D --> E[Pydantic 검증<br/>환각 방어]
    E --> F[(user_ltm)]
    E --> G[(user_glossary)]
    F --> H[시스템 프롬프트 주입]
    G --> H
    H --> I[다음 추천]
    I -.누적.-> A
```

### 설계 판단 — LTM은 자연어가 아니라 코드로 저장한다

증류 프롬프트는 **자연어 서술을 명시적으로 금지**합니다.

```
금지:  "사용자는 저녁에 차를 마실 때 만족도가 높다"
허용:  {"loc": "L_KJG", "time": "Evening", "item": "tea", "score": "H"}
```

모든 LTM 항목은 코드와 키워드로 구성된 dict이며, 코드의 의미는 사용자별 약어 사전이 관리합니다(`L_CAFE1`=장소, `A_RUN`=활동, `E_KJG`=인물). 이유는 둘입니다.

1. **토큰 경제성.** LTM은 매 호출마다 시스템 프롬프트에 주입됩니다. 자연어는 사용량에 비례해 늘어나 결국 컨텍스트 윈도우를 잠식하지만, 코드는 증가폭이 완만합니다.
2. **기계 판독성.** 코드는 필터링·집계·프로그래밍적 추론이 가능하지만, 자연어는 다시 LLM에게 읽히는 것 외에 할 수 있는 일이 없습니다.

약어 사전은 재생성이 아니라 재사용됩니다. 프롬프트가 기존 code 우선 사용을 지시하고 신규 개체에만 새 code를 만들게 하므로, 특정 인물이나 장소가 수개월의 기록에 걸쳐 안정된 식별자를 유지합니다.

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
              │  · 자정 일일 압축          │
              │  · 5분 주기 넛지 체크      │
              └────────────────────────────┘
```

**스케줄러를 분리한 이유.** APScheduler를 API 서버 안에서 돌리면 API 워커를 늘릴 때마다 모든 잡이 중복 실행됩니다. 분리하면 API는 수평 확장하면서 잡은 단일 인스턴스로 유지되고, API를 재시작해도 스케줄이 흔들리지 않습니다.

---

## 엔지니어링 하이라이트

코드를 열어볼 가치가 있는 지점들입니다.

### LLM 전역 동시성 상한

기동 시 한 번 설정되는 `asyncio.Semaphore`가 프로세스 전체의 OpenAI 동시 호출을 제한합니다. 없다면 백그라운드 증류 태스크가 몰릴 때 연결이 무제한으로 열리고, 내가 통제하는 경계가 아니라 공급자 쪽 레이트 리밋에서 터집니다.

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

Serper 검색 결과는 `TTLCache`에 보관됩니다(장소 30분, 인물 60분). 검색 비용과 그 결과를 소비했을 OpenAI 호출을 동시에 줄입니다. JWKS 공개키는 최초 조회 후 프로세스 수명 동안 캐시됩니다.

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

---

## 테스트

```bash
cd backend && pytest
# 17 passed
```

| 스위트 | 검증 대상 |
|---|---|
| `test_auth.py` | JWT 검증 분기 — 정상, 만료, 서명 불일치, audience 불일치, 형식 오류. 테스트 전용 고정 시크릿으로 격리해 실제 크리덴셜에 의존하지 않음 |
| `test_repository_idor.py` | 체이닝을 기록하는 가짜 쿼리 빌더로, update·delete·bulk resequence·푸시 구독 삭제에서 `user_id` 필터가 실제로 쿼리에 전달되는지 검증 |
| `test_time_utils.py` | 시간 파싱·포매팅 순수 함수 |

IDOR 스위트가 특히 볼 만합니다. 반환값을 모킹하는 대신 쿼리 빌더의 **호출 로그**를 캡처하므로, `.eq("user_id", ...)`가 빠지는 회귀는 함수가 그럴듯한 데이터를 계속 반환하더라도 테스트에서 잡힙니다.

---

## 기술 스택

| 계층 | 사용 기술 |
|---|---|
| **프론트엔드** | Next.js 16.2 (App Router), React 19.2, TypeScript, Tailwind CSS v4 |
| **상태 / 데이터** | TanStack Query v5, React Context |
| **인터랙션** | dnd-kit (재배치 보드), Recharts (행복도 대시보드), 네이버 지도 JS SDK |
| **백엔드** | FastAPI, 전 구간 비동기, Pydantic v2 + pydantic-settings |
| **DB / 인증** | Supabase (PostgreSQL, ES256/HS256 JWT 기반 Auth) |
| **AI** | OpenAI API, 모델은 설정으로 교체 가능 |
| **배치** | 전용 워커 프로세스의 APScheduler |
| **레이트 리밋** | Redis(Lua 슬라이딩 윈도우) + 인메모리 폴백 |
| **외부 API** | Serper(검색), 네이버 지도, 티맵, 카카오 로컬, Nominatim |
| **푸시** | Web Push (VAPID) + 서비스 워커 |

---

## 프로젝트 구조

```
backend/
├── app/
│   ├── core/
│   │   ├── auth.py           # JWT 검증, ES256/HS256 분기, DEV_MODE
│   │   ├── config.py         # Settings + prod fail-closed 검증
│   │   ├── middleware.py     # Request ID · 처리시간 로깅 · 레이트 리미터
│   │   ├── retry.py          # 지수 백오프, tenacity + 폴백 구현
│   │   ├── scheduler.py      # 잡 정의 (자정 압축, 넛지 스윕)
│   │   ├── state.py          # 클라이언트 lifespan 관리
│   │   └── weekly_report.py  # 주간 행복도 집계
│   ├── db/repository.py      # 모든 DB 접근 — IDOR 방어가 여기 있음
│   ├── models/schemas.py     # Pydantic 요청/응답 모델
│   ├── routers/              # schedules · resequence · nudges · reports ·
│   │                         # push · navigation · cron · users
│   ├── services/
│   │   ├── ai.py             # 프롬프트, 파싱, Ghost Distillation
│   │   ├── context.py        # LTM / 히스토리 / 실시간 검색 수집
│   │   ├── mobility_engine.py# 3중 API 오케스트레이션
│   │   └── push.py           # Web Push 발송
│   └── utils/time.py
├── scheduler_worker.py       # 독립 APScheduler 프로세스
├── tests/                    # 테스트 17개
└── main.py

frontend/
├── app/
│   ├── (app)/                # 타임라인 · 캘린더 · 행복도 · 재배치
│   └── (auth)/               # 로그인 · 회원가입
├── components/
│   ├── GhostBlock.tsx        # 반투명 AI 제안 블록
│   ├── resequence/ResequenceBoard.tsx  # dnd-kit 이상적 하루 보드
│   ├── Timeline.tsx · TimelineRow.tsx
│   ├── WeeklyDashboard.tsx · HappinessGauge.tsx
│   └── NaverMap.tsx · MobilityCard.tsx
├── hooks/                    # useSchedule · useNudges · useMobility · ...
├── lib/authFetch.ts          # Bearer 토큰 주입 래퍼
└── contexts/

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
uvicorn main:app --reload

# 스케줄러 (별도 터미널 — 반드시 1개만 실행)
python scheduler_worker.py

# 프론트엔드
cd frontend
npm install
cp .env.local.example .env.local
npm run dev
```

Supabase 프로젝트에 필요한 테이블이 준비되어 있어야 합니다(`schedules`, `user_ltm`, `user_glossary`, `nudges`, `push_subscriptions`, `transport_logs`, `happiness_reports`).

두 예시 환경 파일이 의도적으로 분리되어 있습니다. `backend/.env.example`은 서버 전용이며 Next.js가 읽지 않고, `frontend/.env.local.example`은 설계상 브라우저로 나가는 `NEXT_PUBLIC_*` 값을 담습니다(각 콘솔에서 도메인 제한 필수). 두 파일의 네이버 Client ID는 **서로 다른 크리덴셜**입니다 — 백엔드 쪽 ID/Secret 쌍은 서버사이드 REST 지오코딩용이고, 프론트엔드 쪽은 지도 SDK 로딩용입니다.

---

## 알려진 한계

숨기는 쇼케이스보다 명시하는 쇼케이스가 낫다고 판단해 그대로 적습니다.

| 영역 | 상태 |
|---|---|
| **Row Level Security** | 미적용. 백엔드가 RLS를 우회하는 서비스 롤 키를 사용하므로 현재는 애플리케이션 레이어의 `user_id` 필터링이 유일한 집행 지점입니다. 클라이언트 직접 데이터 경로가 생기는 시점에 이중 방어로 도입 예정 |
| **부하 테스트** | 미실시. 개발 규모를 넘는 동시 사용자 동작은 미검증 |
| **테스트 커버리지** | 인증·IDOR·시간 유틸 17개. 서비스·라우터·증류 파이프라인은 미커버 |
| **모바일** | 데스크톱 웹 전용. PWA 기반(서비스 워커, Web Push)은 있으나 네이티브 클라이언트 없음 |
| **외부 캘린더** | Google Calendar / Outlook 동기화 미지원. OAuth 스캐폴딩은 있으나 양방향 동기화 미구현 |
| **localhost 하드코딩** | 일부 리다이렉트 URL과 API 베이스가 아직 로컬 개발을 전제 |

---

<div align="center">

**"Google Calendar는 10년을 써도 첫날과 같은 도구입니다. SYNC는 그렇지 않습니다."**

</div>
