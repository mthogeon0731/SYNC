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
