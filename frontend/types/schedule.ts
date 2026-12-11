export interface ScheduleSuggestion {
  original_id:    string;
  title:          string;
  category:       string;
  suggested_hour: number;
  duration:       number;
  reason:         string;
}

export interface TransitInfoCache {
  walking: { minutes: number; meters: number } | null;
  transit: { minutes: number; summary: string } | null;
  driving: { minutes: number; meters: number } | null;
  preferred_mode: string | null;
}

// GET /api/schedules 응답 행(DB snake_case) — Ghost 수락·Google 가져오기 행은 문자열 컬럼이 NULL일 수 있음
export interface ScheduleRow {
  id: number | string;
  date: string;
  hour: number;
  duration: number;
  title: string;
  location: string | null;
  address: string | null;
  dest_lat: number | null;
  dest_lng: number | null;
  with_who: string | null;
  category: string | null;
  insight: string | null;
  memo: string | null;
  time_str: string | null;
  rating: number | null;
  rating_note: string | null;
  transit_info: TransitInfoCache | null;
}

export interface Schedule {
  id: number | string;
  hour: number;
  date: string;
  duration: number;
  title: string;
  location: string;
  address?: string;
  destLat?: number;
  destLng?: number;
  withWho: string;
  category?: string;
  insight: string;
  memo: string;
  timeStr: string;
  rating?: number;
  ratingNote?: string;
  transitInfo?: TransitInfoCache | null;
}
