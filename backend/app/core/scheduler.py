"""배치 잡 및 넛지 트리거 스케줄러."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Any

from supabase import AsyncClient

import httpx

from app.db.repository import ScheduleRepository
from app.services.ai import generate_meeting_prep_nudge
from app.services.push import send_push_to_user

logger = logging.getLogger(__name__)

# ── 넛지 잡 상수 & 상태 ────────────────────────────────────────────
_NUDGE_AHEAD_MIN: float = 15 / 60   # 탐지 시작: 미팅 15분 전부터
_NUDGE_AHEAD_MAX: float = 20 / 60   # 탐지 종료: 미팅 20분 전까지 (5분 윈도우 = 인터벌과 일치)
_NUDGE_SEND_BEFORE_MIN: int = 15    # Push 전송 기준: 미팅 정확히 15분 전

# in-memory 중복 트리거 방지 (프로세스 재시작 시 초기화됨)
# 매일 자정 배치 잡(run_daily_job_all_users) 실행 시 함께 초기화
_nudged_ids: set[str] = set()
_bg_tasks:   set[asyncio.Task] = set()  # create_task GC 방지용 reference 유지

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
    1. with_who가 있어야 함 (혼자 하는 활동 제외)
    2. 카테고리가 _PRODUCTIVE_CATEGORIES → True
    3. 카테고리가 _EXCLUDED_CATEGORIES → False
    4. 그 외(카테고리 모호 or 미분류) → title 키워드로 판단
    """
    if not schedule.get("with_who"):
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
    yesterday_obj = date.today() - timedelta(days=1)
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

    yesterday_str = (date.today() - timedelta(days=1)).isoformat()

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


# ── Killer Nudge: 5분 간격 넛지 트리거 ───────────────────────────

async def run_nudge_check_job(
    supabase: AsyncClient,
    openai: Any,
    http: httpx.AsyncClient,
) -> None:
    """5분 간격 넛지 트리거 잡.

    Pipeline:
    1. 현재 시각 기준 15분 이내 시작할 전체 유저 일정 조회
    2. 생산적 활동 필터링 + 중복 제거
    3. 미팅 준비 넛지 AI 생성 → nudges 테이블 저장 + OS Push 전송
    """
    now = datetime.now()
    date_str = now.date().isoformat()
    now_float = now.hour + now.minute / 60.0

    repo = ScheduleRepository(supabase)

    try:
        upcoming = await repo.get_upcoming_schedules_for_nudge(
            date=date_str,
            hour_gte=now_float + _NUDGE_AHEAD_MIN,
            hour_lt=now_float + _NUDGE_AHEAD_MAX,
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

    logger.info("🔔 [Nudge] 미팅 준비 넛지 탐지 | count=%d date=%s", len(new_schedules), date_str)

    # ── 미팅 준비 넛지 — AI 생성(즉시) + Push(정확히 15분 전) ────
    # _nudged_ids 선 등록으로 다음 1분 인터벌 중복 방지
    for schedule in new_schedules:
        _nudged_ids.add(schedule["id"])

    sem = asyncio.Semaphore(5)  # OpenAI 동시 호출 상한

    async def _prep_one(schedule: dict) -> None:
        async with sem:
            uid = schedule["user_id"]
            try:
                # 1. AI 넛지 즉시 생성 (17~18분 전, 약 5~10초 소요)
                content = await generate_meeting_prep_nudge(
                    openai=openai,
                    http=http,
                    repo=ScheduleRepository(supabase),
                    user_id=uid,
                    schedule=schedule,
                )

                # 2. DB 저장
                bg_repo = ScheduleRepository(supabase)
                await bg_repo.insert_nudge(
                    user_id=uid,
                    nudge_type="meeting_prep",
                    content=content,
                    schedule_id=schedule["id"],
                )

                # 3. 정확히 미팅 15분 전까지 대기
                meeting_dt = datetime(
                    date.today().year, date.today().month, date.today().day,
                    int(schedule["hour"]),
                    int((schedule["hour"] % 1) * 60),
                )
                send_at = meeting_dt - timedelta(minutes=_NUDGE_SEND_BEFORE_MIN)
                delay_sec = (send_at - datetime.now()).total_seconds()

                if delay_sec > 0:
                    logger.debug(
                        "🔔 [Nudge] Push 대기 중 | %.1f초 후 전송 | title=%s",
                        delay_sec, schedule["title"],
                    )
                    await asyncio.sleep(delay_sec)

                # 4. 정확히 15분 전 Push 전송
                h = int(schedule["hour"])
                m = int((schedule["hour"] % 1) * 60)
                period = "오전" if h < 12 else "오후"
                h12 = h % 12 or 12
                time_label = f"{period} {h12:02d}:{m:02d}"

                await send_push_to_user(
                    repo=bg_repo,
                    user_id=uid,
                    title=f"{time_label}에 '{schedule['title']}'이 있습니다",
                    body=content[:100],
                )
                logger.info(
                    "🔔 [Nudge] Push 전송 완료 | user_id=%s title=%s",
                    uid, schedule["title"],
                )
            except Exception:
                logger.exception(
                    "🔔 [Nudge] 준비 넛지 실패 | user_id=%s title=%s",
                    uid, schedule["title"],
                )

    # create_task: 잡 함수는 즉시 반환, sleep+push는 백그라운드에서 실행
    # _bg_tasks로 reference 유지 → GC 조기 수거 방지
    for schedule in new_schedules:
        t = asyncio.create_task(_prep_one(schedule))
        _bg_tasks.add(t)
        t.add_done_callback(_bg_tasks.discard)