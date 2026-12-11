// 주 단위 행복 리포트 조회 훅 — GET /api/reports/happiness/week (react-query, 5분 캐시는 앱 기본값)
import { useQuery } from "@tanstack/react-query";
import { authFetch, API_BASE } from "@/lib/authFetch";

export interface WeekReport {
  content: string;
  created_at: string | null;
  record_count: number;
  avg_rating: number;
  days_rated: number;
  trend: { day: string; score: number; count?: number }[];
  radar: { subject: string; value: number }[];
}

export interface WeekReportData {
  week_start: string;
  week_end: string;
  in_progress: boolean;
  rated_count: number;
  report: WeekReport | null;
}

export const weekReportKey = (start: string) => ["happiness-week", start] as const;

export async function fetchWeekReport(start: string, method: "GET" | "POST" = "GET"): Promise<WeekReportData> {
  const res = await authFetch(`${API_BASE}/api/reports/happiness/week?start=${start}`, { method });
  if (!res.ok) throw new Error(`주 리포트 ${method} 실패 (${res.status})`);
  return res.json();
}

/** start: 그 주 월요일(YYYY-MM-DD) */
export function useWeekReport(start: string) {
  return useQuery({ queryKey: weekReportKey(start), queryFn: () => fetchWeekReport(start) });
}
