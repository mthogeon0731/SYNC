import { useState, useEffect, useMemo } from "react";
import { Schedule } from "@/types/schedule";
import { authFetch } from "@/lib/authFetch";

export interface TravelBlock {
  mode:     string;   // "walk" | "transit" | "drive"
  label:    string;   // "도보" | "대중교통" | "자차"
  icon:     string;   // "🚶" | "🚇" | "🚗"
  minutes:  number;
  departAt: number;   // 출발 시각 (float hour, 예: 12.25 = 12:15)
}

// Key = 도착 일정의 id — 해당 일정 앞에 이 블록을 표시
export type TravelMap = Record<string, TravelBlock | null>;

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function useTravelBetween(sortedSchedules: Schedule[]): TravelMap {
  const [travelMap, setTravelMap] = useState<TravelMap>({});

  // 좌표가 있는 연속 일정 쌍만 추출
  const pairs = useMemo(() => {
    const result: Array<{ from: Schedule; to: Schedule }> = [];
    for (let i = 0; i < sortedSchedules.length - 1; i++) {
      const from = sortedSchedules[i];
      const to   = sortedSchedules[i + 1];
      if (from.destLat && from.destLng && to.destLat && to.destLng) {
        result.push({ from, to });
      }
    }
    return result;
  }, [sortedSchedules]);

  // 쌍의 실질적 변화를 감지하는 key — 좌표·시간 변경 시에만 API 재호출
  const pairsKey = useMemo(
    () => pairs.map(p => `${p.from.id}→${p.to.id}@${p.to.hour}`).join("|"),
    [pairs],
  );

  useEffect(() => {
    if (pairs.length === 0) {
      setTravelMap({});
      return;
    }

    let cancelled = false;

    Promise.all(
      pairs.map(async ({ from, to }) => {
        try {
          const res = await authFetch(`${API_BASE}/api/navigation/between`, {
            method:  "POST",
            headers: { "Content-Type": "application/json" },
            body:    JSON.stringify({
              from_lat: from.destLat,
              from_lng: from.destLng,
              to_lat:   to.destLat,
              to_lng:   to.destLng,
            }),
          });
          if (!res.ok) return [String(to.id), null] as const;

          const data = await res.json();
          if (!data.minutes) return [String(to.id), null] as const;

          const block: TravelBlock = {
            mode:     data.preferred_mode ?? "walk",
            label:    data.label          ?? "이동",
            icon:     data.icon           ?? "🚶",
            minutes:  data.minutes,
            departAt: to.hour - data.minutes / 60,  // 역산: 도착 시각 - 이동 시간
          };
          return [String(to.id), block] as const;
        } catch {
          return [String(to.id), null] as const;
        }
      }),
    ).then((results) => {
      if (cancelled) return;
      const map: TravelMap = {};
      results.forEach(([id, block]) => { map[id] = block; });
      setTravelMap(map);
    });

    return () => { cancelled = true; };
  // pairsKey가 변화할 때만 재요청 (pairs 배열 참조 변화 무시)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pairsKey]);

  return travelMap;
}
