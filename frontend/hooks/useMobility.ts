import { useCallback, useEffect, useState } from "react";
import { authFetch, API_BASE } from "@/lib/authFetch";
import { TransitInfoCache } from "@/types/schedule";

export type TransportMode = "walk" | "transit" | "drive";

export interface WalkingResult  { minutes: number; meters: number }
export interface TransitResult  { minutes: number; summary: string }
export interface DrivingResult  { minutes: number; meters: number }

export interface MobilityData {
  walking:        WalkingResult  | null;
  transit:        TransitResult  | null;
  driving:        DrivingResult  | null;
  preferred_mode: TransportMode  | null;
}

// Tmap 3종이 모두 실패하면 전부 null — 이런 결과는 캐시로 저장·사용하지 않고 다시 계산
const hasRoute = (d: TransitInfoCache | MobilityData) => !!(d.walking || d.transit || d.driving);

export function useMobility(
  destCoords: { lat: number; lng: number } | null,
  options?: {
    cachedData?: TransitInfoCache | null;
    onSaveCache?: (data: TransitInfoCache) => void;
  },
) {
  const { cachedData, onSaveCache } = options ?? {};

  const [data, setData]         = useState<MobilityData | null>(cachedData as MobilityData ?? null);
  const [loading, setLoading]   = useState(false);
  const [gpsError, setGpsError] = useState(false);
  // '권한 허용'을 누르면 위치 요청을 다시 보낸다(브라우저가 권한을 다시 묻게)
  const [attempt, setAttempt]   = useState(0);

  useEffect(() => {
    // STEP A: 캐시 적중 — API 호출 없이 즉시 렌더링
    if (cachedData && hasRoute(cachedData)) {
      setData(cachedData as MobilityData);
      setLoading(false);
      return;
    }

    // STEP C: 캐시 미스 — Tmap API 호출
    if (!destCoords) return;
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setGpsError(true);
      return;
    }

    // 좌표가 바뀌면 이전 요청 결과를 버림 — 늦게 온 이전 목적지 응답이 화면·DB 캐시를 덮어쓰지 않도록
    let cancelled = false;
    setLoading(true);
    setData(null);
    setGpsError(false);

    navigator.geolocation.getCurrentPosition(
      async ({ coords }) => {
        if (cancelled) return;
        try {
          const res = await authFetch(`${API_BASE}/api/navigation`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              origin_lat: coords.latitude,
              origin_lng: coords.longitude,
              dest_lat:   destCoords.lat,
              dest_lng:   destCoords.lng,
            }),
          });
          if (res.ok) {
            const result: MobilityData = await res.json();
            if (cancelled) return;
            setData(result);
            // API 결과를 즉시 DB에 캐싱 (유효한 경로가 하나라도 있을 때만 — 실패 결과가 영구 캐시되지 않도록)
            if (hasRoute(result)) onSaveCache?.(result as TransitInfoCache);
          }
        } catch {
          // 네트워크 오류 → 조용히 실패
        } finally {
          if (!cancelled) setLoading(false);
        }
      },
      () => { if (cancelled) return; setLoading(false); setGpsError(true); },
      { timeout: 6000, maximumAge: 60_000 },
    );
    return () => { cancelled = true; };
  // !!cachedData: null→데이터 전환 시 재실행, 좌표 변경 시 재실행, attempt: 위치 권한 재시도
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [destCoords?.lat, destCoords?.lng, !!cachedData, attempt]);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  const logChoice = useCallback(async (mode: TransportMode) => {
    try {
      await authFetch(`${API_BASE}/api/navigation/log`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode }),
      });
    } catch {
      // 로그 실패는 무시
    }
  }, []);

  return { data, loading, logChoice, gpsError, retry };
}
