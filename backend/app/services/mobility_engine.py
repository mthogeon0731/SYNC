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
            logger.info("Naver 지오코딩 결과 없음 | query=%s", query)
            return None
        first = addresses[0]
        coords = Coords(lat=float(first["y"]), lng=float(first["x"]))
        road_addr: str = first.get("roadAddress") or first.get("jibunAddress") or query
        return coords, road_addr
    except Exception as exc:
        logger.warning("Naver 지오코딩 실패 | query=%s error=%s", query, exc)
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
            logger.info("Kakao 지오코딩 결과 없음 | query=%s", query)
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
        logger.warning("Kakao 지오코딩 실패 | query=%s error=%s", query, exc)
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
            logger.info("Nominatim 결과 없음 | query=%s", query)
            return None
        first = results[0]
        coords = Coords(lat=float(first["lat"]), lng=float(first["lon"]))
        return coords, first.get("display_name", query)
    except Exception as exc:
        logger.warning("Nominatim 지오코딩 실패 | query=%s error=%s", query, exc)
        return None


# ── Main orchestrator ─────────────────────────────────────────────────────────

async def build_mobility_plan(
    http: httpx.AsyncClient,
    *,
    origin: Coords,
    destination: Coords,
    tmap_api_key: str,
    mode_history: list[str],
) -> MobilityPlan:
    """3개 이동 수단 병렬 계산 → 선호도 기반 정렬된 MobilityPlan 반환.

    Args:
        http:          공유 AsyncClient (커넥션 풀 재사용)
        origin:        사용자 현재 위치 (GPS)
        destination:   목적지 좌표
        tmap_api_key:  SKT Tmap API 인증 키
        mode_history:  최근 N건 선택 이력 ["transit", "transit", "drive", ...]
    """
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

    preferred = determine_preferred_mode(mode_history)
    if preferred is None:
        valid = {k: v["minutes"] for k, v in raw.items() if v}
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

    logger.info(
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
