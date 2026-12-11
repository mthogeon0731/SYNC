"""배치 잡 및 넛지 트리거 스케줄러."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from supabase import AsyncClient

import httpx

from app.db.repository import USER_SETTINGS_DEFAULTS, ScheduleRepository
from app.services.ai import distill_daily_batch, generate_meeting_prep_nudge
from app.services.context import consecutive_chain, split_people
from app.services.push import send_push_to_user
from app.utils.time import format_time

logger = logging.getLogger(__name__)

# 일정의 date/hour는 KST 기준으로 저장된다 → 서버 OS 시간대(UTC 등)와 무관하게 KST로 계산
_KST = timezone(timedelta(hours=9))


def _kst_now() -> datetime:
    return datetime.now(_KST)


def _split_hour(hour: float) -> tuple[int, int]:
    """float 시각 → (시, 분). int 절삭 대신 반올림 (10:10 = 10.1666… → 10:09가 되는 오차 방지)."""
    return divmod(round(hour * 60), 60)

# ── 넛지 잡 상수 & 상태 ────────────────────────────────────────────
_BRIEFING_LEADS: tuple[int, ...] = (10, 15, 30)  # Settings '미팅 준비 브리핑' 선택지(분 전) — user_settings CHECK와 같음
_NUDGE_WINDOW_MIN: int = 5                       # 탐지 창(분) = 잡 인터벌. 시작까지 [L, L+5)분 남은 미팅을 잡는다

# in-memory 중복 트리거 방지 (프로세스 재시작 시 초기화됨)
# 매일 자정 배치 잡(run_daily_job_all_users) 실행 시 함께 초기화
_nudged_ids: set[str] = set()
_bg_tasks:   set[asyncio.Task] = set()  # create_task GC 방지용 reference 유지
# 미팅 준비 넛지를 동시에 만드는 수 — 프로세스 공용(틱마다 새로 만들면 밀린 틱 수만큼 동시 작업이 겹친다)
_PREP_SEM = asyncio.Semaphore(5)
# 워커 종료 중 — 보낼 시각을 기다리던 푸시를 지금 보낸다 (flush_pending_pushes)
_flushing = False


async def _sleep_until_due(delay_sec: float) -> None:
    """푸시 보낼 시각까지 기다린다. 워커가 종료 중이면 남은 대기를 건너뛴다 — 재배포 때 대기 중이던 푸시를 잃지 않게.

    ponytail: 1초마다 종료 여부를 본다(대기 중인 푸시 수만큼 초당 한 번씩 깨어남). 푸시 예약을 DB(nudges.push_at)로 옮기면 없어진다.
    """
    deadline = time.monotonic() + delay_sec
    while not _flushing and (left := deadline - time.monotonic()) > 0:
        await asyncio.sleep(min(left, 1.0))


async def flush_pending_pushes(timeout: float = 20.0) -> None:
    """워커 종료 시 호출 — 만들어 두고 보낼 시각을 기다리던 푸시를 바로 보내고, 끝나기를 timeout초까지 기다린다.

    최대 5분 일찍 도착하지만 사라지는 것보다 낫다. Railway의 RAILWAY_DEPLOYMENT_DRAINING_SECONDS가 timeout보다 길어야 한다.
    """
    global _flushing
    _flushing = True
    if not _bg_tasks:
        return
    done, pending = await asyncio.wait(list(_bg_tasks), timeout=timeout)
    logger.log(
        logging.WARNING if pending else logging.INFO,
        "🛑 종료 전 푸시 정리 | 끝남=%d 못 끝냄=%d", len(done), len(pending),
    )

# ── 생산적 활동 판단 기준 ──────────────────────────────────────────

# 카테고리만으로 명확히 생산적이라고 판단할 수 있는 목록
_PRODUCTIVE_CATEGORIES: frozenset[str] = frozenset({"학업", "업무"})

# 카테고리만으로 명확히 제외할 목록 (사교적·소비적 활동)
_EXCLUDED_CATEGORIES: frozenset[str] = frozenset({"식사", "운동", "여가", "데이트", "쇼핑", "문화생활", "휴식"})

# 카테고리가 모호할 때(예: 카페) 제목 키워드로 생산성 여부를 판단
_PRODUCTIVE_KEYWORDS: tuple[str, ...] = (
    "공부", "과제", "스터디", "스터디룸",
    "미팅", "회의", "미트업",
    "발표", "프레젠테이션",
    "프로젝트", "리서치", "조사",
    "인터뷰", "면접",
    "멘토링", "코칭", "컨설팅",
    "워크샵", "세미나", "강의", "수업", "튜터링",
    "기획", "브레인스토밍",
)


def _is_productive_activity(schedule: dict) -> bool:
    """넛지 발송 대상 여부 판단.

    조건:
    1. with_who에 실제 사람이 있어야 함 (혼자·'나 홀로' 등 제외)
    2. 카테고리가 _PRODUCTIVE_CATEGORIES → True
    3. 카테고리가 _EXCLUDED_CATEGORIES → False
    4. 그 외(카테고리 모호 or 미분류) → title 키워드로 판단
    """
    if not split_people(schedule.get("with_who")):
        return False

    category = schedule.get("category") or ""

    if category in _PRODUCTIVE_CATEGORIES:
        return True

    if category in _EXCLUDED_CATEGORIES:
        return False

    # 모호한 카테고리(카페 등) or 미분류 → 제목 키워드 검사
    title = (schedule.get("title") or "").lower()
    return any(kw in title for kw in _PRODUCTIVE_KEYWORDS)


_TABLE = "schedules"


async def compile_daily_raw_log(user_id: str, supabase: AsyncClient) -> None:
    """특정 유저의 어제 일정 데이터를 압축 저장."""
    yesterday_obj = _kst_now().date() - timedelta(days=1)
    yesterday_str = yesterday_obj.isoformat()

    # 1. DB에서 어제 날짜 데이터 전체 조회
    query = supabase.table(_TABLE).select("*")
    query = query.eq("user_id", user_id)
    query = query.eq("date", yesterday_str)
    res = await query.execute()

    # 2. 파이썬 내부 필터링 (rating이 있는 데이터만)
    records = [row for row in (res.data or []) if row.get("rating") is not None]

    if not records:
        logger.debug("압축 대상 없음 | user_id=%s date=%s", user_id, yesterday_str)
        return

    # 3. 데이터 초압축 변환 (YYMMDD|HHMM|LOC|ACH|PHY|EXP|RATE)
    compressed_logs = []
    yymmdd = yesterday_obj.strftime("%y%m%d")
    
    for s in records:
        # 시니어 레벨의 간결하고 안전한 기본값 할당 (or 연산자 활용)
        time_val = s.get("time_str") or "00:00"
        hhmm = time_val.replace(":", "")[:4]

        loc = (s.get("location") or "X")[:3].upper()
        ach = s.get("achievement") or "M"
        phy = s.get("physical_status") or "X"
        exp = s.get("expense_context") or "X"
        rate = s.get("rating") or 0

        log_line = f"{yymmdd}|{hhmm}|{loc}|{ach}|{phy}|{exp}|{rate}"
        compressed_logs.append(log_line)

    new_log_string = "\n".join(compressed_logs)

    # 4. happiness_reports 테이블에 누적(Append) 조회
    report_query = supabase.table("happiness_reports").select("id, raw_data_log")
    report_query = report_query.eq("user_id", user_id)
    report_res = await report_query.execute()
    
    if report_res.data:
        report_id = report_res.data[0]["id"]
        existing_log = report_res.data[0].get("raw_data_log") or ""
        updated_log = f"{existing_log}\n{new_log_string}".strip()
        
        # 데이터 업데이트
        update_query = supabase.table("happiness_reports").update({
            "raw_data_log": updated_log,
            "last_updated_at": "now()"
        })
        update_query = update_query.eq("id", report_id)
        await update_query.execute()
        
    else:
        # 신규 데이터 삽입
        await supabase.table("happiness_reports").insert({
            "user_id": user_id,
            "raw_data_log": new_log_string
        }).execute()


async def run_daily_job_all_users(supabase: AsyncClient) -> None:
    """어제 활동이 있는 모든 유저에 대해 병렬 스케줄러 실행."""
    # 하루가 바뀌면 in-memory 넛지 이력 초기화
    _nudged_ids.clear()
    logger.debug("_nudged_ids 초기화 완료")

    yesterday_str = (_kst_now().date() - timedelta(days=1)).isoformat()

    try:
        # 유저 목록 조회
        query = supabase.table(_TABLE).select("user_id, rating")
        query = query.eq("date", yesterday_str)
        res = await query.execute()
        
        # 파이썬 내부에서 중복 없이 user_id 추출
        user_ids = list({
            row["user_id"] 
            for row in (res.data or []) 
            if row.get("rating") is not None
        })
        
    except Exception:
        logger.exception("배치 유저 목록 조회 실패 | date=%s", yesterday_str)
        return

    if not user_ids:
        logger.info("배치 처리 대상 없음 | date=%s", yesterday_str)
        return

    logger.info("배치 시작 | date=%s users=%d", yesterday_str, len(user_ids))

    success = 0
    failed = 0

    # DB Connection Pool 보호를 위해 한 번에 10명씩만 동시 처리하도록 제한 (Semaphore)
    sem = asyncio.Semaphore(10)

    async def bounded_compile(uid: str):
        async with sem:
            await compile_daily_raw_log(uid, supabase)

    # 1000명의 유저라도 병렬로 빠르게 처리 (asyncio.gather)
    tasks = [bounded_compile(uid) for uid in user_ids]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    for uid, result in zip(user_ids, results):
        if isinstance(result, Exception):
            logger.error("배치 단일 유저 실패 | user_id=%s date=%s", uid, yesterday_str, exc_info=result)
            failed += 1
        else:
            success += 1

    logger.info(
        "배치 완료 | date=%s total=%d success=%d failed=%d",
        yesterday_str, len(user_ids), success, failed
    )


# ── 야간 LTM 증류 (워커 02:00 잡 · /api/cron/distill-ltm 공용) ──────
_DISTILL_PARALLEL = 8  # 동시에 처리하는 사용자 수 — OpenAI 호출은 그 안에서 백그라운드 칸 수만큼만 동시에 나간다(services.ai)


async def run_nightly_distill(repo: ScheduleRepository, openai: Any) -> dict:
    """KST 기준 전날 기록이 있는 모든 사용자의 LTM/Glossary를 증류하고 결과 건수를 돌려준다.

    사용자 단위로 동시에 처리한다 — 예전에는 한 명씩 차례로 돌아 소요 시간이 '사용자 수 × OpenAI 응답 시간'이었다.
    한 사용자의 실패는 그 사용자만 failed로 세고 나머지는 계속한다.
    처리한 날짜를 기록하지 않으므로 워커 잡과 cron 엔드포인트를 함께 운용하면 같은 날짜가 두 번 증류된다(하나만 운용).
    Raises: 활성 사용자 목록 조회 실패.
    """
    yesterday = (_kst_now() - timedelta(days=1)).strftime("%Y-%m-%d")
    user_ids = await repo.get_active_users_for_date(date=yesterday)
    counts = {"success": 0, "failed": 0, "skipped": 0}
    sem = asyncio.Semaphore(_DISTILL_PARALLEL)

    async def _one(user_id: str) -> None:
        async with sem:
            try:
                schedules, deltas = await asyncio.gather(
                    repo.list_by_date(user_id=user_id, date=yesterday),
                    repo.get_reflection_deltas_for_date(user_id=user_id, date=yesterday),
                )
                if not schedules and not deltas:
                    counts["skipped"] += 1
                    return
                await distill_daily_batch(
                    openai=openai, repo=repo, user_id=user_id, date=yesterday, schedules=schedules, deltas=deltas,
                )
                counts["success"] += 1
            except Exception:
                logger.exception("야간 LTM 증류 — 유저 실패 | user_id=%s date=%s", user_id, yesterday)
                counts["failed"] += 1

    logger.info("야간 LTM 증류 시작 | date=%s users=%d", yesterday, len(user_ids))
    await asyncio.gather(*(_one(user_id) for user_id in user_ids))
    logger.info("야간 LTM 증류 완료 | date=%s users=%d %s", yesterday, len(user_ids), counts)
    return {"date": yesterday, "total_users": len(user_ids), **counts}


# ── Killer Nudge: 5분 간격 넛지 트리거 ───────────────────────────

def prep_due(schedules: list[dict], leads: dict[str, int], now_float: float) -> list[tuple[dict, int]]:
    """미팅 준비 넛지를 지금 만들 일정과 그 사용자의 브리핑 시점(분).

    시작까지 남은 분이 [L, L+5) 안에 드는 일정만 고른다. L은 사용자 설정이고 없으면 기본 15분이다.
    남은 분은 정수로 반올림해 비교한다 — 정확히 L분 남은 미팅이 부동소수 오차로 빠지지 않도록.
    """
    due = []
    for s in schedules:
        lead = leads.get(s["user_id"], USER_SETTINGS_DEFAULTS["briefing_lead_min"])
        left = round((s["hour"] - now_float) * 60)
        if lead <= left < lead + _NUDGE_WINDOW_MIN:
            due.append((s, lead))
    return due


async def run_nudge_check_job(
    supabase: AsyncClient,
    openai: Any,
    http: httpx.AsyncClient,
) -> None:
    """5분 간격 넛지 트리거 잡.

    Pipeline:
    1. 가장 이른 시점(10분 전)부터 가장 늦은 시점(30분 전)+5분 창까지 시작할 전체 유저 일정 조회
    2. 생산적 활동 필터링 + 중복 제거
    3. 사용자별 브리핑 시점(user_settings, 기본 15분)으로 지금 보낼 일정만 고름 (prep_due)
    4. 미팅 준비 넛지 AI 생성 → nudges 테이블 저장 + 시점에 맞춰 OS Push 전송
    """
    now = _kst_now()
    date_str = now.date().isoformat()
    now_float = now.hour + now.minute / 60.0

    repo = ScheduleRepository(supabase)

    try:
        # 앞뒤 1분 여유 — DB의 부동소수 비교로 경계의 일정이 빠지지 않게. 정확한 판정은 prep_due가 분 단위로 한다
        upcoming = await repo.get_upcoming_schedules_for_nudge(
            date=date_str,
            hour_gte=now_float + (min(_BRIEFING_LEADS) - 1) / 60,
            hour_lt=now_float + (max(_BRIEFING_LEADS) + _NUDGE_WINDOW_MIN + 1) / 60,
        )
    except Exception:
        logger.exception("넛지 잡 — 일정 조회 실패 | date=%s hour=%.2f", date_str, now_float)
        return

    if not upcoming:
        logger.debug("넛지 대상 없음 | date=%s hour=%.2f", date_str, now_float)
        return

    # 생산적 활동만 필터링 (식사·운동·여가 등 제외)
    productive = [s for s in upcoming if _is_productive_activity(s)]
    if not productive:
        logger.debug("넛지 대상 없음 (비생산적 활동만 존재) | date=%s", date_str)
        return

    # 이미 넛지를 발송한 일정 제외
    new_schedules = [s for s in productive if s["id"] not in _nudged_ids]
    if not new_schedules:
        logger.debug("신규 넛지 대상 없음 (모두 기처리) | date=%s", date_str)
        return

    # 사용자별 브리핑 시점 — 못 읽으면 모두 기본 15분으로 보낸다(알림만 보내는 동작이라 시점을 고정하던 때와 같게)
    try:
        settings = await repo.get_settings_for_users(user_ids=[s["user_id"] for s in new_schedules])
        leads = {uid: v["briefing_lead_min"] for uid, v in settings.items()}
    except Exception:
        logger.exception("넛지 잡 — 알림 설정 조회 실패, 기본 15분으로 판정 | date=%s", date_str)
        leads = {}

    due = prep_due(new_schedules, leads, now_float)
    if not due:
        logger.debug("넛지 대상 없음 (사용자별 시점 밖) | date=%s hour=%.2f", date_str, now_float)
        return

    logger.info("🔔 [Nudge] 미팅 준비 넛지 탐지 | count=%d date=%s", len(due), date_str)

    # ── 미팅 준비 넛지 — AI 생성(즉시) + Push(정확히 L분 전) ────
    # _nudged_ids 선 등록으로 다음 인터벌 중복 방지
    for schedule, _ in due:
        _nudged_ids.add(schedule["id"])

    async def _prep_one(schedule: dict, lead: int) -> None:
        uid = schedule["user_id"]
        try:
            # 1~2. AI 넛지 생성 + DB 저장 — 세마포어는 OpenAI 동시 호출 구간에만 건다
            #      (대기·Push까지 잡고 있으면 6번째 미팅부터 생성이 최대 수 분 밀림)
            async with _PREP_SEM:
                content = await generate_meeting_prep_nudge(
                    openai=openai,
                    http=http,
                    repo=ScheduleRepository(supabase),
                    user_id=uid,
                    schedule=schedule,
                    lead_min=lead,
                )
            bg_repo = ScheduleRepository(supabase)
            await bg_repo.insert_nudge(
                user_id=uid,
                nudge_type="meeting_prep",
                content=content,
                schedule_id=schedule["id"],
            )

            # 3. 정확히 미팅 L분 전까지 대기 (KST 기준)
            h, m = _split_hour(schedule["hour"])
            meeting_dt = datetime(now.year, now.month, now.day, tzinfo=_KST) + timedelta(hours=h, minutes=m)
            send_at = meeting_dt - timedelta(minutes=lead)
            delay_sec = (send_at - _kst_now()).total_seconds()

            if delay_sec > 0:
                logger.debug("🔔 [Nudge] Push 대기 중 | %.1f초 후 전송 | schedule_id=%s", delay_sec, schedule["id"])
                await _sleep_until_due(delay_sec)

            # 4. 정확히 L분 전 Push 전송
            period = "오전" if h < 12 else "오후"
            h12 = h % 12 or 12
            time_label = f"{period} {h12:02d}:{m:02d}"

            sent = await send_push_to_user(
                repo=bg_repo,
                user_id=uid,
                title=f"{time_label}에 '{schedule['title']}'이 있습니다",
                body=content[:100],
            )
            # 구독이 없거나 전부 실패하면 sent=0 — 넛지 미도달을 운영 로그에서 구분할 수 있게 WARNING
            logger.log(
                logging.INFO if sent else logging.WARNING,
                "🔔 [Nudge] Push 전송 결과 | user_id=%s schedule_id=%s sent=%d",
                uid, schedule["id"], sent,
            )
        except Exception:
            logger.exception(
                "🔔 [Nudge] 준비 넛지 실패 | user_id=%s schedule_id=%s",
                uid, schedule["id"],
            )

    # create_task: 잡 함수는 즉시 반환, sleep+push는 백그라운드에서 실행
    # _bg_tasks로 reference 유지 → GC 조기 수거 방지
    for schedule, lead in due:
        t = asyncio.create_task(_prep_one(schedule, lead))
        _bg_tasks.add(t)
        t.add_done_callback(_bg_tasks.discard)


# ── Killer Nudge: 회복 넛지 — 연속 일정 뒤 15분 휴식 블록 ──────────
_RECOVERY_MIN_CHAIN: int  = 3        # 쉬는 시간 없이 이어진 일정이 이 건수 이상이면 회복 넛지 (미팅 준비 원칙 8과 같은 기준)
_RECOVERY_MINUTES: int    = 15       # 휴식 블록 길이
_RECOVERY_WINDOW: float   = 5 / 60   # 판정 창: 앞으로 5분 안에 끝나는 일정 (잡 인터벌과 일치)
_RECOVERY_LOOKBACK: float = 4.0      # 최근 4시간 안에 시작한 일정만 '곧 끝나는 일정' 후보로 조회
_RECOVERY_TITLE: str      = "회복 휴식"


def recovery_slot(rows: list[dict], schedule: dict) -> float | None:
    """schedule까지 쉬는 시간 없이 3건 이상 이어졌고 끝난 직후 15분이 비어 있으면 휴식 시작 시각, 아니면 None.

    rows: schedule이 속한 당일 일정 (hour 오름차순).
    다음 일정이 15분 안에 시작하면 사슬이 이어지는 중이므로 None — 사슬의 마지막 일정이 끝날 때 다시 판정한다.
    이미 넣은 휴식 블록도 슬롯을 차지하므로 같은 자리에 두 번 넣지 않는다 (중복 방지).
    """
    if (schedule.get("category") or "") in _EXCLUDED_CATEGORIES:
        return None
    if len(consecutive_chain(rows, schedule)) + 1 < _RECOVERY_MIN_CHAIN:
        return None
    # 분 단위 정수로 비교 — 정확히 15분 빈 간격이 부동소수 오차로 '겹침'이 되지 않도록
    end = round((schedule["hour"] + schedule["duration"]) * 60)
    if end + _RECOVERY_MINUTES > 24 * 60:
        return None  # 자정을 넘기는 블록은 만들지 않음
    busy = any(
        r.get("id") != schedule.get("id")
        and round(r["hour"] * 60) < end + _RECOVERY_MINUTES
        and round((r["hour"] + r["duration"]) * 60) > end
        for r in rows
    )
    return None if busy else end / 60


async def run_recovery_check_job(supabase: AsyncClient) -> None:
    """5분 간격 회복 넛지 잡 (Killer Nudge — Recovery).

    Pipeline:
    1. 앞으로 5분 안에 끝나는 전체 유저 일정 조회
    2. recovery_slot 판정 — 쉬는 시간 없이 3건 이상 이어졌고 끝난 직후 15분이 비어 있는가
    3. '회복 휴식' 15분 블록 + nudges(recovery) 즉시 저장 — 블록이 슬롯을 차지해 재실행·재시작 시 중복을 막는다
    4. 일정이 끝나는 시각(= 휴식 시작)에 맞춰 OS Push
    """
    now = _kst_now()
    date_str = now.date().isoformat()
    now_float = now.hour + now.minute / 60.0

    repo = ScheduleRepository(supabase)
    try:
        # ponytail: PostgREST는 hour+duration으로 거를 수 없어 시작 시각 창으로 받고 종료 시각은 파이썬에서 거른다.
        #           4시간 넘는 단일 일정이 사슬 끝이면 놓친다. 유저가 늘어 하드 상한 경고가 뜨면 종료 시각 RPC로 승격
        recent = await repo.get_upcoming_schedules_for_nudge(
            date=date_str,
            hour_gte=now_float - _RECOVERY_LOOKBACK,
            hour_lt=now_float + _RECOVERY_WINDOW,
        )
    except Exception:
        logger.exception("회복 넛지 잡 — 일정 조회 실패 | date=%s hour=%.2f", date_str, now_float)
        return

    # 직전 1분까지 겹쳐 본다 — 틱 실행 시각이 분 경계에서 흔들려도 놓치지 않고, 두 번 판정돼도 블록이 슬롯을 차지해 중복되지 않음
    ending = [s for s in recent if now_float - 1 / 60 <= s["hour"] + s["duration"] < now_float + _RECOVERY_WINDOW]
    if not ending:
        return

    # 회복 휴식 자동 추가를 끈 사용자는 건너뛴다. 설정을 못 읽으면 이번 회차는 넣지 않는다
    # — 캘린더에 쓰는 동작이라 사용자의 선택을 확인한 뒤에만 쓴다
    try:
        settings = await repo.get_settings_for_users(user_ids=[s["user_id"] for s in ending])
    except Exception:
        logger.exception("회복 넛지 잡 — 알림 설정 조회 실패, 이번 회차는 건너뜀 | date=%s hour=%.2f", date_str, now_float)
        return
    ending = [s for s in ending if settings[s["user_id"]]["recovery_auto"]]

    async def _push_at(uid: str, start: float, title: str, body: str) -> None:
        try:
            h, m = _split_hour(start)
            send_at = datetime(now.year, now.month, now.day, tzinfo=_KST) + timedelta(hours=h, minutes=m)
            delay_sec = (send_at - _kst_now()).total_seconds()
            if delay_sec > 0:
                await _sleep_until_due(delay_sec)
            sent = await send_push_to_user(repo=ScheduleRepository(supabase), user_id=uid, title=title, body=body)
            logger.log(
                logging.INFO if sent else logging.WARNING,
                "🔋 [Recovery] Push 전송 결과 | user_id=%s sent=%d", uid, sent,
            )
        except Exception:
            logger.exception("🔋 [Recovery] Push 실패 | user_id=%s", uid)

    for schedule in ending:
        uid = schedule["user_id"]
        try:
            # 매번 새로 읽는다 — 같은 창에서 같은 유저의 일정이 둘 끝나도 앞서 넣은 블록이 보여 중복되지 않음
            rows = await repo.list_by_date(user_id=uid, date=date_str)
            start = recovery_slot(rows, schedule)
            if start is None:
                continue
            chain = consecutive_chain(rows, schedule) + [schedule]
            await repo.insert({
                "user_id":  uid,
                "date":     date_str,
                "title":    _RECOVERY_TITLE,
                "category": "휴식",
                "hour":     start,
                "duration": _RECOVERY_MINUTES / 60,
                "time_str": f"{format_time(start)} - {format_time(start + _RECOVERY_MINUTES / 60)}",
            })
            content = (
                f"{format_time(chain[0]['hour'])} '{chain[0]['title']}'부터 '{schedule['title']}'까지 "
                f"{len(chain)}건이 쉬는 시간 없이 이어졌습니다. "
                f"{format_time(start)}부터 {_RECOVERY_MINUTES}분을 휴식으로 막아 두었습니다."
            )
            await repo.insert_nudge(user_id=uid, nudge_type="recovery", content=content, schedule_id=schedule["id"])
        except Exception:
            logger.exception("🔋 [Recovery] 회복 넛지 생성 실패 | user_id=%s schedule_id=%s", uid, schedule.get("id"))
            continue

        logger.info("🔋 [Recovery] 휴식 블록 생성 | user_id=%s start=%s chain=%d", uid, format_time(start), len(chain))
        t = asyncio.create_task(_push_at(
            uid, start,
            title=f"연속 일정 {len(chain)}건 뒤 {_RECOVERY_MINUTES}분 휴식을 잡아 두었습니다",
            body=content,
        ))
        _bg_tasks.add(t)
        t.add_done_callback(_bg_tasks.discard)