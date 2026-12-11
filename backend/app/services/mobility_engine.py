"""Mobility Engine — Triple-API 오케스트레이터.

역할 분리:
  - Naver Maps REST API : 서버사이드 지오코딩 (장소명 → 좌표 + 도로명 주소)
  - Tmap Base API       : 도보 / 자차 소요 시간 (실시간 교통 반영)
  - Tmap Transit API    : 버스 + 지하철 통합 소요 시간

진입점: build_mobility_plan()
  - 3개 API 병렬 호출
  - 사용자 선택 이력 기반 선호 수단 결정 (70% 임계치)
  - 선호 수단 우선 → 소요 시간 오름차순 정렬된 RouteCard 리스트 반환
"""
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable

import httpx

from app.core.config import get_settings
from app.services.mobility import fetch_driving_time, fetch_transit_time, fetch_walking_time

logger = logging.getLogger(__name__)

_NAVER_GEOCODE_URL = "https://naveropenapi.apigw.ntruss.com/map-geocode/v2/geocode"

_MODE_META: dict[str, dict] = {
    "walk":    {"label": "도보",     "icon": "🚶", "tmap_car_code": 30},
    "transit": {"label": "대중교통", "icon": "🚇", "tmap_car_code": 10},
    "drive":   {"label": "자차",     "icon": "🚗", "tmap_car_code": 0},
}


@dataclass(frozen=True)
class Coords:
    lat: float
    lng: float


@dataclass
class RouteCard:
    mode: str           # "walk" | "transit" | "drive"
    label: str          # "도보" | "대중교통" | "자차"
    icon: str           # "🚶" | "🚇" | "🚗"
    minutes: int
    meters: int | None          # 도보/자차: 거리(m), 대중교통: None
    summary: str | None         # 대중교통: 경로 요약, 도보/자차: None
    is_preferred: bool
    tmap_car_code: int          # Tmap 딥링크 carCode (도보:30 대중:10 자차:0)


@dataclass
class MobilityPlan:
    cards: list[RouteCard]      # preferred 우선 → 시간순 정렬
    preferred_mode: str | None
    destination_coords: Coords


# ── Pure functions ────────────────────────────────────────────────────────────

def determine_preferred_mode(
    history: list[str],
    threshold: float = 0.7,
) -> str | None:
    """최근 선택 이력에서 임계치 초과 수단을 반환. 미달 또는 이력 없으면 None.

    threshold=0.7 : 최근 10건 중 7건 이상 같은 수단 선택 시 preferred 승격
    """
    if not history:
        return None
    counts = Counter(history)
    top_mode, top_count = counts.most_common(1)[0]
    return top_mode if top_count / len(history) >= threshold else None


# ── Naver Maps REST geocoding (서버사이드) ─────────────────────────────────────

async def geocode_with_naver(
    http: httpx.AsyncClient,
    *,
    query: str,
    client_id: str,
    client_secret: str,
) -> tuple[Coords, str] | None:
    """Naver Maps REST API: 장소명/주소 → (좌표, 도로명 주소).

    클라이언트 사이드 JS SDK로 처리할 수 없는 서버사이드 지오코딩에 사용.
    client_id 또는 client_secret 미설정 시 None 반환 (기능 비활성화).
    """
    if not client_id or not client_secret:
        logger.debug("Naver 지오코딩 비활성화 — NCP 키 미설정")
        return None
    try:
        res = await http.get(
            _NAVER_GEOCODE_URL,
            params={"query": query},
            headers={
                "X-NCP-APIGW-API-KEY-ID": client_id,
                "X-NCP-APIGW-API-KEY": client_secret,
            },
            timeout=5.0,
        )
        res.raise_for_status()
        addresses = res.json().get("addresses", [])
        if not addresses:
            logger.info("Naver 지오코딩 결과 없음")
            return None
        first = addresses[0]
        coords = Coords(lat=float(first["y"]), lng=float(first["x"]))
        road_addr: str = first.get("roadAddress") or first.get("jibunAddress") or query
        return coords, road_addr
    except Exception as exc:
        logger.warning("Naver 지오코딩 실패 | error=%s", type(exc).__name__)
        return None


# ── Kakao Local API geocoding (키워드 검색, 상호명 정확도 최상) ──────────────────

_KAKAO_KEYWORD_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"

async def geocode_with_kakao(
    http: httpx.AsyncClient,
    *,
    query: str,
    rest_api_key: str,
) -> tuple[Coords, str] | None:
    """Kakao Local API (키워드 장소 검색): 상호명/장소명 → (좌표, 도로명 주소).

    Naver REST보다 상호명(예: '텐퍼센트커피 금정역AK점') 검색 정확도가 높음.
    rest_api_key 미설정 시 None 반환 (기능 비활성화).
    """
    if not rest_api_key:
        logger.debug("Kakao 지오코딩 비활성화 — REST API 키 미설정")
        return None
    try:
        res = await http.get(
            _KAKAO_KEYWORD_URL,
            params={"query": query, "size": 1},
            headers={"Authorization": f"KakaoAK {rest_api_key}"},
            timeout=5.0,
        )
        res.raise_for_status()
        documents = res.json().get("documents", [])
        if not documents:
            logger.info("Kakao 지오코딩 결과 없음")
            return None
        first = documents[0]
        coords = Coords(lat=float(first["y"]), lng=float(first["x"]))
        road_addr: str = (
            first.get("road_address_name")
            or first.get("address_name")
            or query
        )
        return coords, road_addr
    except Exception as exc:
        logger.warning("Kakao 지오코딩 실패 | error=%s", type(exc).__name__)
        return None


# ── Nominatim geocoding (OpenStreetMap, 무료/구독 불필요) ────────────────────────

_NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"

async def geocode_with_nominatim(
    http: httpx.AsyncClient,
    *,
    query: str,
) -> tuple[Coords, str] | None:
    """OpenStreetMap Nominatim: 장소명/주소 → (좌표, display_name).

    NCP Geocoding API 구독 없이 즉시 사용 가능. 한국 주소 커버리지 양호.
    Rate limit: 1 req/s — 일정 생성 시 단건 호출이므로 문제 없음.
    """
    cfg = get_settings()
    try:
        res = await http.get(
            _NOMINATIM_URL,
            params={"q": query, "format": "json", "limit": 1, "countrycodes": "kr"},
            headers={"User-Agent": f"SYNC-LifeOS/1.0 (contact:{cfg.nominatim_contact_email})"},
            timeout=5.0,
        )
        res.raise_for_status()
        results = res.json()
        if not results:
            logger.info("Nominatim 결과 없음")
            return None
        first = results[0]
        coords = Coords(lat=float(first["lat"]), lng=float(first["lon"]))
        return coords, first.get("display_name", query)
    except Exception as exc:
        logger.warning("Nominatim 지오코딩 실패 | error=%s", type(exc).__name__)
        return None


# ── 이동 시간 캐시 (Tmap 호출 바로 앞단) ──────────────────────────────────────

_CACHE_TTL = timedelta(days=7)          # 세 수단을 모두 받은 결과
# 일부 수단만 받은 결과 — 가까워서 대중교통 경로가 없는 정상 경우와 일시 실패를 구분할 수 없어 짧게 둔다
_CACHE_TTL_PARTIAL = timedelta(days=1)


async def _travel_times(
    http: httpx.AsyncClient,
    *,
    origin: Coords,
    destination: Coords,
    tmap_api_key: str,
    cache,
    may_fetch: Callable[[], Awaitable[bool]] | None = None,
) -> dict[str, dict | None]:
    """수단별 원본 결과 {walk, transit, drive} (없는 수단은 None).

    같은 좌표 쌍(소수 4자리 ≈ 11m 반올림)은 캐시에서 읽고 Tmap을 부르지 않는다.
    세 수단이 모두 실패한 결과는 저장하지 않는다(실패가 굳지 않게).
    캐시 조회·저장이 실패하면(테이블 미적용 포함) 캐시 없이 Tmap 결과를 그대로 쓴다.
    may_fetch가 있으면 캐시에 없을 때만 물어보고, False면 Tmap을 부르지 않는다(호출자의 사용 한도).
    """
    key = f"{origin.lat:.4f},{origin.lng:.4f}>{destination.lat:.4f},{destination.lng:.4f}"

    if cache is not None:
        try:
            hit = await cache.get_travel_times(route_key=key)
        except Exception as exc:
            # 예외 메시지에 좌표(route_key)가 담길 수 있어 종류만 남긴다
            logger.warning("이동 시간 캐시 조회 실패 — Tmap 직접 호출 | %s", type(exc).__name__)
            hit = None
        if hit:
            return {mode: hit.get(mode) for mode in _MODE_META}

    # 한도는 Tmap을 실제로 부를 때만 센다 — 캐시에서 읽은 요청까지 세면 평소 화면 이동만으로 한도가 찬다
    if may_fetch is not None and not await may_fetch():
        return {mode: None for mode in _MODE_META}

    common = dict(
        api_key=tmap_api_key,
        origin_lat=origin.lat,
        origin_lng=origin.lng,
        dest_lat=destination.lat,
        dest_lng=destination.lng,
    )

    walk_r, transit_r, drive_r = await asyncio.gather(
        fetch_walking_time(http, **common),
        fetch_transit_time(http, **common),
        fetch_driving_time(http, **common),
        return_exceptions=True,
    )

    raw: dict[str, dict | None] = {
        "walk":    walk_r    if isinstance(walk_r,    dict) else None,
        "transit": transit_r if isinstance(transit_r, dict) else None,
        "drive":   drive_r   if isinstance(drive_r,   dict) else None,
    }

    found = sum(1 for v in raw.values() if v)
    if cache is not None and found:
        ttl = _CACHE_TTL if found == len(raw) else _CACHE_TTL_PARTIAL
        try:
            await cache.upsert_travel_times(
                route_key=key, modes=raw, expires_at=datetime.now(timezone.utc) + ttl,
            )
        except Exception as exc:
            logger.warning("이동 시간 캐시 저장 실패 | %s", type(exc).__name__)

    return raw


# ── Main orchestrator ─────────────────────────────────────────────────────────

async def build_mobility_plan(
    http: httpx.AsyncClient,
    *,
    origin: Coords,
    destination: Coords,
    tmap_api_key: str,
    mode_history: list[str],
    cache=None,
    may_fetch: Callable[[], Awaitable[bool]] | None = None,
) -> MobilityPlan:
    """3개 이동 수단 병렬 계산 → 선호도 기반 정렬된 MobilityPlan 반환.

    Args:
        http:          공유 AsyncClient (커넥션 풀 재사용)
        origin:        사용자 현재 위치 (GPS)
        destination:   목적지 좌표
        tmap_api_key:  SKT Tmap API 인증 키
        mode_history:  최근 N건 선택 이력 ["transit", "transit", "drive", ...]
        cache:         이동 시간 캐시 저장소 (get_travel_times / upsert_travel_times). None이면 매번 Tmap 호출
        may_fetch:     캐시에 없어 Tmap을 불러야 할 때만 호출되는 한도 확인. False면 카드 없는 계획을 돌려준다
    """
    raw = await _travel_times(
        http, origin=origin, destination=destination, tmap_api_key=tmap_api_key, cache=cache, may_fetch=may_fetch,
    )

    # 선호 수단은 사용자 이력에 따라 달라지므로 캐시하지 않고 요청마다 고른다
    valid = {k: v["minutes"] for k, v in raw.items() if v}
    preferred = determine_preferred_mode(mode_history)
    # 이력상 선호 수단의 결과가 없으면(API 실패·미탐색) 없는 카드를 가리키지 않도록 가장 빠른 수단으로 폴백
    if preferred not in valid:
        preferred = min(valid, key=lambda k: valid[k]) if valid else None

    cards: list[RouteCard] = []
    for mode, result in raw.items():
        if result is None:
            continue
        meta = _MODE_META[mode]
        cards.append(RouteCard(
            mode=mode,
            label=meta["label"],
            icon=meta["icon"],
            minutes=result["minutes"],
            meters=result.get("meters"),
            summary=result.get("summary"),
            is_preferred=(mode == preferred),
            tmap_car_code=meta["tmap_car_code"],
        ))

    cards.sort(key=lambda c: (not c.is_preferred, c.minutes))

    # 사용자 GPS 좌표(약 11m 정밀도)가 담겨 요청마다 상시 기록하지 않도록 DEBUG
    logger.debug(
        "MobilityPlan 완료 | origin=(%.4f,%.4f) dest=(%.4f,%.4f) preferred=%s cards=%s",
        origin.lat, origin.lng,
        destination.lat, destination.lng,
        preferred,
        [(c.mode, c.minutes) for c in cards],
    )

    return MobilityPlan(
        cards=cards,
        preferred_mode=preferred,
        destination_coords=destination,
    )
