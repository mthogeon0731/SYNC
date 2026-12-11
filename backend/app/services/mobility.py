"""Tmap Triple-Engine 이동 시간 계산 서비스.

- fetch_walking_time  : Tmap 보행자 경로 API
- fetch_driving_time  : Tmap 자동차 경로 API (실시간 교통 포함)
- fetch_transit_time  : Tmap 대중교통 경로 API (버스 + 지하철 통합)

모든 함수: 실패 시 None 반환 (callers에서 gather + return_exceptions 처리)
"""
from __future__ import annotations

import logging

import httpx

logger = logging.getLogger(__name__)

_TMAP_BASE = "https://apis.openapi.sk.com/tmap"


def _tmap_headers(api_key: str) -> dict:
    return {"appKey": api_key, "Content-Type": "application/json"}


async def fetch_walking_time(
    http: httpx.AsyncClient,
    *,
    api_key: str,
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
) -> dict | None:
    """Tmap 보행자 경로: 도보 소요 시간(분) + 거리(m)."""
    try:
        res = await http.post(
            f"{_TMAP_BASE}/routes/pedestrian?version=1&format=json",
            headers=_tmap_headers(api_key),
            json={
                "startX": str(origin_lng),
                "startY": str(origin_lat),
                "endX": str(dest_lng),
                "endY": str(dest_lat),
                "reqCoordType": "WGS84GEO",
                "resCoordType": "WGS84GEO",
                "startName": "출발지",
                "endName": "도착지",
            },
            timeout=8.0,
        )
        res.raise_for_status()
        features = res.json().get("features", [])
        if not features:
            return None
        props = features[0].get("properties", {})
        return {
            "minutes": max(1, round(props.get("totalTime", 0) / 60)),
            "meters": int(props.get("totalDistance", 0)),
        }
    except Exception as exc:
        logger.warning("Tmap 보행자 경로 실패 | %s", exc)
        return None


async def fetch_driving_time(
    http: httpx.AsyncClient,
    *,
    api_key: str,
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
) -> dict | None:
    """Tmap 자동차 경로: 실시간 교통 반영 소요 시간(분) + 거리(m)."""
    try:
        res = await http.post(
            f"{_TMAP_BASE}/routes?version=1&format=json",
            headers=_tmap_headers(api_key),
            json={
                "startX": str(origin_lng),
                "startY": str(origin_lat),
                "endX": str(dest_lng),
                "endY": str(dest_lat),
                "reqCoordType": "WGS84GEO",
                "resCoordType": "WGS84GEO",
            },
            timeout=8.0,
        )
        res.raise_for_status()
        features = res.json().get("features", [])
        if not features:
            return None
        props = features[0].get("properties", {})
        return {
            "minutes": max(1, round(props.get("totalTime", 0) / 60)),
            "meters": int(props.get("totalDistance", 0)),
        }
    except Exception as exc:
        logger.warning("Tmap 자동차 경로 실패 | %s", exc)
        return None


async def fetch_transit_time(
    http: httpx.AsyncClient,
    *,
    api_key: str,
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
) -> dict | None:
    """Tmap 대중교통 경로: 버스+지하철 통합 소요 시간(분) + 경로 요약."""
    try:
        res = await http.post(
            "https://apis.openapi.sk.com/transit/routes",
            headers=_tmap_headers(api_key),
            json={
                "startX": origin_lng,
                "startY": origin_lat,
                "endX": dest_lng,
                "endY": dest_lat,
                "lang": 0,
                "format": "json",
                "count": 1,
            },
            timeout=10.0,
        )
        res.raise_for_status()
        itineraries = (
            res.json()
            .get("metaData", {})
            .get("plan", {})
            .get("itineraries", [])
        )
        if not itineraries:
            return None

        best = itineraries[0]
        duration_sec = best.get("totalTime", 0)
        legs = best.get("legs", [])

        transit_legs = [lg for lg in legs if lg.get("mode") not in ("WALK",)]
        if transit_legs:
            parts = []
            for lg in transit_legs[:2]:
                mode = lg.get("mode", "")
                route = lg.get("route") or ""  # routeColor(예: 0052A4)는 색상 코드라 노선명으로 쓰지 않음
                label = {
                    "BUS": "버스", "SUBWAY": "지하철", "RAIL": "기차",
                    "TRAIN": "기차", "EXPRESSBUS": "고속버스",
                }.get(mode, mode)
                parts.append(f"{label} {route}".strip())
            summary = " → ".join(parts)
        else:
            summary = "도보"

        return {
            "minutes": max(1, round(duration_sec / 60)),
            "summary": summary,
        }
    except Exception as exc:
        logger.warning("Tmap 대중교통 경로 실패 | %s", exc)
        return None
