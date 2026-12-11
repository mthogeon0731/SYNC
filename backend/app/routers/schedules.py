"""schedules 및 insight API 라우터.

- 모든 클라이언트/Repository: Depends() 주입
- 모든 엔드포인트: JWT 인증 필수 (CurrentUserDep)
- 모든 DB 쿼리: user_id 필터 강제 (IDOR 방어)
- 에러 detail: 내부 정보 노출 없음 (_ERR_* 상수)
- update/delete: 0행 응답을 404로 변환 (조용한 실패 방지)
- BackgroundTasks: lifespan 레벨 클라이언트 직접 주입 (수명 안전)
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Annotated, Any, AsyncIterator

from cachetools import TTLCache
from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query, status

from app.core.auth import CurrentUserDep
from app.core.config import get_settings
from app.core.deps import HttpDep, OpenAIDep, RepoDep
from app.core.limits import user_budget, within_budget
from app.core.state import get_openai, get_supabase
from app.db.repository import ScheduleRepository
from app.models.schemas import (
    DateStr,
    InsightRequest,
    InsightResponse,
    ResequenceItem,
    ScheduleCreateRequest,
    ScheduleSuggestion,
    ScheduleUpdateRequest,
)
from app.services.ai import (
    AIBusyError,
    distill_and_update_ltm,
    generate_insight_text,
    generate_schedule_suggestions,
    openai_request_slot,
    parse_schedule,
)
from app.services.graph import project_schedules
from app.services.mobility_engine import geocode_with_kakao, geocode_with_naver, geocode_with_nominatim
from app.utils.time import format_time, parse_time_to_float

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

_ERR_INTERNAL  = "서버 내부 오류가 발생했습니다. 잠시 후 다시 시도해주세요."
_ERR_AI        = "AI 응답 처리 중 오류가 발생했습니다. 잠시 후 다시 시도해주세요."
_ERR_NOT_FOUND = "일정을 찾을 수 없거나 수정 권한이 없습니다."

# 이 필드가 채워진 수정은 '사람·만족도' 정보가 추가된 것 → 해당 일정을 다시 증류
_DISTILL_TRIGGER_FIELDS = ("memo", "with_who", "rating", "rating_note")
# 이 필드가 바뀌면 그래프의 사람·장소·카테고리·시간대 연결이 달라진다 → 증류 조건이 아니어도 투영은 다시
_GRAPH_FIELDS = ("hour", "location", "category", "with_who")

# 사용자 기준 분당 한도 — OpenAI를 부르는 동작만 (일일 상한은 settings.rate_limit_ai_daily, app.core.limits)
_SUGGEST_PER_MIN = 20
_DISTILL_PER_MIN = 30
# 재배열 요청 한 번에 받는 일정 수 (하루 조회 상한 query_max_limit과 같은 크기)
_RESEQUENCE_MAX_ITEMS = 200
_INSIGHT_BUDGET = user_budget("ai", "insight", get_settings().rate_limit_insight)


async def _insight_admission(user_id: CurrentUserDep) -> AsyncIterator[None]:
    """일정 등록을 들이는 순서 — 인증 → OpenAI 칸 → 사용자 한도. scope="function"으로 건다(응답·증류 전에 칸 반납).

    인증이 먼저다: 로그인하지 않은 요청이 칸과 대기 줄을 차지하지 못한다.
    한도는 칸 뒤에 센다: 자리가 없어 503으로 돌아간 요청이 일일 한도를 쓰지 않는다.
    파싱 → 인사이트 두 번의 OpenAI 호출이 이 칸 하나를 이어 쓴다.
    """
    async with openai_request_slot():
        await _INSIGHT_BUDGET(user_id)
        yield


# 추천 결과 캐시 — Calendar를 오늘로 열 때마다 불리는 조회라, 입력이 같으면 10분 동안 OpenAI를 다시 부르지 않는다.
# 키에 미완료 일정과 오늘 일정의 시간 배치가 들어 있어 일정이 바뀌면 바로 새로 계산한다 (프로세스 메모리 — 복제본마다 따로 둔다)
_SUGGEST_CACHE: TTLCache[tuple, list[dict]] = TTLCache(maxsize=1000, ttl=600)


async def _distill_updated_schedule(*, user_id: str, schedule_id: str, distill: bool = True) -> None:
    """수정된 일정 전체를 다시 읽어 Ghost Distillation 실행 (BackgroundTask 전용).

    distill=False(시간·장소·카테고리만 바뀐 경우)면 LLM 증류 없이 그래프 투영만 다시 한다.
    """
    repo = ScheduleRepository(get_supabase())
    try:
        row = await repo.get_schedule(user_id=user_id, schedule_id=schedule_id)
    except Exception:
        logger.exception("재증류용 일정 조회 실패 | schedule_id=%s user_id=%s", schedule_id, user_id)
        return
    if not row:
        return
    if distill:
        await distill_and_update_ltm(get_openai(), repo, user_id, row)  # 그래프 투영 포함
    else:
        await project_schedules(repo, user_id, [row])


# ── Ghost Block 추천 조회 ─────────────────────────────────────────
@router.get("/schedules/suggestions", response_model=list[ScheduleSuggestion])
async def get_schedule_suggestions(
    repo: RepoDep,
    openai: OpenAIDep,
    user_id: CurrentUserDep,
    # Query를 기본값 자리에 두면 DateStr의 형식·실제 날짜 검증이 빠진다 — Annotated 안에 함께 적는다
    date: Annotated[DateStr, Query(description="오늘 날짜 (YYYY-MM-DD)")],
):
    """어제 미완료 일정 → LTM 분석 → 오늘 최적 시간 추천 (Ghost Block)."""
    try:
        yesterday = (datetime.strptime(date, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
        unfinished, todays_schedules = await asyncio.gather(
            repo.get_unrated_schedules_for_date(user_id=user_id, date=yesterday),
            repo.list_by_date(user_id=user_id, date=date),
        )
        # 이미 오늘로 옮긴(수락한) 일정은 다시 추천하지 않음 — 원본은 미평가로 남아 있어 매번 재추천되던 문제
        todays_titles = {(s.get("title") or "").strip() for s in todays_schedules}
        # 휴식(회복 넛지가 넣은 '회복 휴식' 포함)은 미룬 할 일이 아니므로 미평가여도 재추천하지 않음
        unfinished = [
            s for s in unfinished
            if (s.get("title") or "").strip() not in todays_titles and s.get("category") != "휴식"
        ]
        if not unfinished:
            return []
        cache_key = (
            user_id, date,
            tuple(sorted(str(s["id"]) for s in unfinished)),
            tuple((s.get("hour"), s.get("duration")) for s in todays_schedules),
        )
        if (cached := _SUGGEST_CACHE.get(cache_key)) is not None:
            return cached
        # 화면에 들어올 때마다 불리는 조회다 — OpenAI를 실제로 부를 때만 사용자 한도를 쓰고, 넘으면 추천 없이 돌려준다
        if not await within_budget(user_id, "ai", "suggest", _SUGGEST_PER_MIN):
            return []
        suggestions = await generate_schedule_suggestions(
            openai=openai,
            repo=repo,
            user_id=user_id,
            target_date=date,
            unfinished=unfinished,
            todays_schedules=todays_schedules,
        )
        _SUGGEST_CACHE[cache_key] = suggestions
        return suggestions
    except AIBusyError:
        return []  # OpenAI 자리가 없다 — 추천은 화면이 자동으로 부르는 부가 기능이라 오류 대신 빈 목록으로 돌려준다
    except Exception:
        logger.exception("Ghost 추천 조회 실패 | date=%s user_id=%s", date, user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_INTERNAL)


# ── Ghost Block 수락 — AI 없이 직접 일정 생성 ─────────────────────
@router.post("/schedules", status_code=status.HTTP_201_CREATED)
async def create_schedule_direct(
    req: ScheduleCreateRequest,
    repo: RepoDep,
    user_id: CurrentUserDep,
):
    """Ghost Block 수락용 직접 일정 생성 (AI 분석 없이).

    original_id가 있으면 원본의 동행인·장소·좌표를 이어받는다(미팅 넛지·인물 기억이 끊기지 않도록).
    """
    end_hour = req.hour + req.duration
    record = {
        "user_id":  user_id,
        "date":     req.date,
        "title":    req.title,
        "category": req.category,
        "hour":     req.hour,
        "duration": req.duration,
        "time_str": f"{format_time(req.hour)} - {format_time(end_hour)}",
    }
    try:
        if req.original_id:
            original = await repo.get_schedule(user_id=user_id, schedule_id=req.original_id)
            for key in ("with_who", "location", "address", "dest_lat", "dest_lng"):
                if original and original.get(key) is not None:
                    record[key] = original[key]
        await repo.insert(record)
    except Exception:
        logger.exception("직접 일정 생성 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_INTERNAL)
    return {"message": "생성 완료"}


# ── 일정 조회 ─────────────────────────────────────────────────────
@router.get("/schedules")
async def get_schedules(
    repo: RepoDep,
    user_id: CurrentUserDep,
    date: Annotated[DateStr, Query(description="조회할 날짜 (YYYY-MM-DD)")],
):
    """날짜별 일정 목록 조회 — 본인 데이터만 반환."""
    try:
        return await repo.list_by_date(user_id=user_id, date=date)
    except Exception:
        logger.exception("일정 조회 실패 | date=%s user_id=%s", date, user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_INTERNAL)


# ── 인사이트 생성 + DB 저장 ────────────────────────────────────────
@router.post(
    "/insight",
    response_model=InsightResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_insight_admission, scope="function")],
)
async def generate_insight(
    req: InsightRequest,
    repo: RepoDep,
    openai: OpenAIDep,
    http: HttpDep,
    user_id: CurrentUserDep,
    background_tasks: BackgroundTasks,
):
    """일정 입력 → AI 분석 → 인사이트 반환 + DB 저장.

    Ghost Distillation 파이프라인:
    1. parse + insight 생성 (동기 응답 경로)
    2. DB insert (동기 응답 경로)
    3. 유저에게 201 즉시 반환
    4. distill_and_update_ltm을 BackgroundTasks로 실행 (비동기 메모리 증류)

    BackgroundTask 클라이언트 주입 전략 (이슈 #1 수정):
    - openai: Depends()로 주입된 객체는 요청 완료 후 수명이 불확실.
      lifespan이 관리하는 _state.openai (get_openai())를 직접 사용.
    - repo: ScheduleRepository는 stateless이므로 새 인스턴스 생성.
    """
    try:
        parsed = await parse_schedule(openai, req.title)
    except Exception:
        logger.exception("일정 파싱 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_AI)

    hour     = parse_time_to_float(req.hour)
    title    = parsed.title    or req.title
    location = parsed.location
    cfg      = get_settings()

    # insight 생성 + 지오코딩 병렬 실행 (레이턴시 추가 없음)
    # 반환값: (road_address | None, lat | None, lng | None)
    async def _geocode_location() -> tuple[str | None, float | None, float | None]:
        if not location:
            return parsed.address, None, None

        # 1차: Kakao Local API (상호명/키워드 검색 정확도 최상)
        if cfg.kakao_rest_api_key:
            kakao_result = await geocode_with_kakao(
                http,
                query=location,
                rest_api_key=cfg.kakao_rest_api_key,
            )
            if kakao_result:
                coords, road_address = kakao_result
                logger.info("Kakao 지오코딩 성공")  # 장소명·주소·좌표는 개인 위치 기록이라 로그에 남기지 않는다
                return road_address, coords.lat, coords.lng

        # 2차: Naver REST API (도로명 주소 정확도 높음)
        if cfg.naver_map_client_id:
            naver_result = await geocode_with_naver(
                http,
                query=location,
                client_id=cfg.naver_map_client_id,
                client_secret=cfg.naver_map_client_secret,
            )
            if naver_result:
                coords, road_address = naver_result
                logger.info("Naver 지오코딩 성공")
                return road_address, coords.lat, coords.lng

        # 3차: Nominatim (OpenStreetMap, 무료/구독 불필요 — 최후 폴백)
        nominatim_result = await geocode_with_nominatim(http, query=location)
        if nominatim_result:
            coords, _ = nominatim_result
            logger.info("Nominatim 지오코딩 성공")
            return parsed.address, coords.lat, coords.lng

        return parsed.address, None, None

    async def _geocode_or_skip() -> tuple[str | None, float | None, float | None]:
        # 좌표는 부가 정보다 — 지오코딩이 실패해도 일정 등록은 계속한다. 여기서 예외가 먼저 나가면 gather가 끝나면서
        # 아직 돌던 인사이트 호출이 '칸을 쥔 요청' 표시만 가진 채 남아, 칸 없이 OpenAI를 부르게 된다
        try:
            return await _geocode_location()
        except Exception:
            logger.exception("지오코딩 실패 — 좌표 없이 저장 | user_id=%s", user_id)
            return parsed.address, None, None

    try:
        insight_text, geocode_result = await asyncio.gather(
            generate_insight_text(
                openai=openai,
                http=http,
                repo=repo,
                user_id=user_id,
                title=title,
                date=req.date,
                hour=hour,
                duration=req.duration,
                location=location,
                with_who=parsed.with_who or req.with_who,
                category=parsed.category,
                location_kind=parsed.location_kind,
            ),
            _geocode_or_skip(),
        )
    except Exception:
        logger.exception("인사이트 생성 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_AI)

    resolved_address, dest_lat, dest_lng = geocode_result

    start_t, end_t = format_time(hour), format_time(hour + req.duration)

    schedule_data = {
        "date":            req.date,
        "title":           title,
        "hour":            hour,
        "duration":        req.duration,
        "location":        location,
        "address":         resolved_address,
        "dest_lat":        dest_lat,
        "dest_lng":        dest_lng,
        "with_who":        parsed.with_who or req.with_who,
        "category":        parsed.category,
        "insight":         insight_text,
        "time_str":        f"{start_t} - {end_t}",
        "user_id":         user_id,
        # 히든 메타데이터 (Ghost Distillation 재료)
        "achievement":      parsed.achievement,
        "physical_status":  parsed.physical_status,
        "expense_context":  parsed.expense_context,
        "meal_habit":       parsed.meal_habit,
    }

    try:
        saved = await repo.insert(schedule_data)
    except Exception:
        logger.exception("DB 저장 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_INTERNAL)

    # 이슈 #1 수정: lifespan 레벨 클라이언트 직접 주입 (수명 안전)
    # repo는 stateless이므로 lifespan supabase client로 새 인스턴스 생성
    bg_openai = get_openai()
    bg_repo   = ScheduleRepository(get_supabase())

    background_tasks.add_task(
        distill_and_update_ltm,
        openai=bg_openai,
        repo=bg_repo,
        user_id=user_id,
        new_schedule={**schedule_data, "id": (saved or {}).get("id")},  # id: 그래프 투영용
    )

    return InsightResponse(insight=insight_text)


# ── 일정 수정 ──────────────────────────────────────────────────────
@router.put("/schedules/{schedule_id}", status_code=status.HTTP_200_OK)
async def update_schedule(
    schedule_id: str,
    req: ScheduleUpdateRequest,
    repo: RepoDep,
    user_id: CurrentUserDep,
    background_tasks: BackgroundTasks,
):
    """일정 수정 — 본인 소유 레코드만 수정 가능.

    메모·동행인·별점·회고가 담긴 수정이면 응답 후 해당 일정을 백그라운드로 재증류한다.
    """
    # 이슈 #3 수정: 히든 필드 포함
    update_data: dict[str, Any] = {
        k: v
        for k, v in {
            "date":            req.date,
            "title":           req.title,
            "hour":            req.hour,
            "duration":        req.duration,
            "location":        req.location,
            "address":         req.address,
            "dest_lat":        req.dest_lat,
            "dest_lng":        req.dest_lng,
            "with_who":        req.with_who,
            "category":        req.category,
            "insight":         req.insight,
            "memo":            req.memo,
            "rating":          req.rating,
            "rating_note":     req.rating_note,
            "time_str":        req.time_str,
            # 히든 메타데이터 (이슈 #3 수정: 누락되어 있던 필드 추가)
            "achievement":      req.achievement,
            "physical_status":  req.physical_status,
            "expense_context":  req.expense_context,
            "meal_habit":       req.meal_habit,
        }.items()
        if v is not None
    }
    # transit_info: null 전송도 허용 (장소 변경 시 캐시 초기화)
    if "transit_info" in req.model_fields_set:
        update_data["transit_info"] = req.transit_info
    if not update_data:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="업데이트할 데이터가 없습니다.",
        )
    try:
        updated = await repo.update(
            user_id=user_id,
            schedule_id=schedule_id,
            data=update_data,
        )
    except Exception:
        logger.exception("일정 수정 실패 | schedule_id=%s user_id=%s", schedule_id, user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_INTERNAL)

    if updated == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=_ERR_NOT_FOUND)

    distill = any(update_data.get(k) not in (None, "") for k in _DISTILL_TRIGGER_FIELDS)
    # 증류는 OpenAI 호출 — 사용자 한도를 넘으면 수정은 그대로 저장하고 증류만 건너뛴다 (당일 기록은 야간 배치가 다시 읽는다)
    if distill and not await within_budget(user_id, "ai", "distill", _DISTILL_PER_MIN):
        logger.warning("증류 한도 초과 — 이번 수정의 증류를 건너뜀 | user_id=%s schedule_id=%s", user_id, schedule_id)
        distill = False
    if distill or any(k in update_data for k in _GRAPH_FIELDS):
        background_tasks.add_task(_distill_updated_schedule, user_id=user_id, schedule_id=schedule_id, distill=distill)

    return {"message": "수정 성공"}


# ── 일정 삭제 ──────────────────────────────────────────────────────
@router.delete("/schedules/{schedule_id}", status_code=status.HTTP_200_OK)
async def delete_schedule(
    schedule_id: str,
    repo: RepoDep,
    user_id: CurrentUserDep,
):
    """일정 삭제 — 본인 소유 레코드만 삭제 가능."""
    try:
        deleted = await repo.delete(user_id=user_id, schedule_id=schedule_id)
    except Exception:
        logger.exception("일정 삭제 실패 | schedule_id=%s user_id=%s", schedule_id, user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_INTERNAL)

    if deleted == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=_ERR_NOT_FOUND)

    return {"message": "삭제 완료"}


# ── 일정 재배열 (Resequencing) ────────────────────────────────────
@router.patch("/schedules/resequence", status_code=status.HTTP_200_OK)
async def resequence_schedules(
    repo: RepoDep,
    user_id: CurrentUserDep,
    payload: list[ResequenceItem] = Body(..., max_length=_RESEQUENCE_MAX_ITEMS),
):
    """드래그 앤 드롭 재배열 결과를 단일 Bulk Upsert로 저장.

    HTTP Method: PATCH (기존 리소스의 부분 수정 — REST 의미론)

    N+1 해결 (CTO 지적):
        기존: for item in payload: await repo.update(...)  →  N회 DB 쿼리
        수정: repo.bulk_resequence()  →  소유권 검증 1회 + upsert 1회 = 총 2회 고정

    IDOR 방어:
        bulk_resequence 내부에서 user_id 소유권 사전 검증 후
        미소유 id는 upsert 대상에서 제외하고 응답에 명시.

    프론트엔드 payload: [{"id": "uuid", "hour": 9.5}, ...]
    """
    if not payload:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="재배열 데이터가 없습니다.",
        )

    try:
        updated_count, unauthorized_ids = await repo.bulk_resequence(
            user_id=user_id,
            items=[item.model_dump() for item in payload],
        )
    except Exception:
        logger.exception("재배열 실패 | user_id=%s", user_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_ERR_INTERNAL)

    if unauthorized_ids:
        # 타인 레코드 접근 시도 → 403 (업데이트된 것과 무관하게 보안 위반 명시)
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail=f"수정 권한이 없는 일정이 포함되어 있습니다: {unauthorized_ids}",
        )

    return {"message": "재배열 완료", "updated": updated_count}