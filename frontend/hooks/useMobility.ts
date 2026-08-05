import { useCallback, useEffect, useState } from "react";
import { authFetch } from "@/lib/authFetch";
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

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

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

  useEffect(() => {
    // STEP A: 캐시 적중 — API 호출 없이 즉시 렌더링
    if (cachedData) {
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

    setLoading(true);
    setData(null);
    setGpsError(false);

    navigator.geolocation.getCurrentPosition(
      async ({ coords }) => {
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
            setData(result);
            // API 결과를 즉시 DB에 캐싱
            onSaveCache?.(result as TransitInfoCache);
          }
        } catch {
          // 네트워크 오류 → 조용히 실패
        } finally {
          setLoading(false);
        }
      },
      () => { setLoading(false); setGpsError(true); },
      { timeout: 6000, maximumAge: 60_000 },
    );
  // !!cachedData: null→데이터 전환 시 재실행, 좌표 변경 시 재실행
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [destCoords?.lat, destCoords?.lng, !!cachedData]);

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

  return { data, loading, logChoice, gpsError };
}
