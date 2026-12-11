// Graph 탭 공용 정의 — 레인(유형) 순서·이름, 만족도 구간 이름, 통계 문구·날짜 형식
import type { GraphNodeType, GraphStats } from "@/types/graph";

// 왼쪽부터 언제 → 무엇을 → 누구와 → 어디서. 유형은 색이 아니라 레인 위치로 구분한다
export const LANES: { type: GraphNodeType; label: string; hint: string }[] = [
  { type: "timeslot", label: "시간대", hint: "언제" },
  { type: "category", label: "활동",   hint: "무엇을" },
  { type: "person",   label: "사람",   hint: "누구와" },
  { type: "place",    label: "장소",   hint: "어디서" },
];

export const TYPE_LABEL: Record<GraphNodeType, string> = {
  timeslot: "시간대",
  category: "활동",
  person:   "사람",
  place:    "장소",
};

export const SLOT_ORDER = ["Morning", "Afternoon", "Evening", "Night"];

/** 별점이 있을 때만 평균 — 별점 없는 노드·연결은 null */
export function avgOf(s: Pick<GraphStats, "rated" | "avg_rating">): number | null {
  return s.rated && s.avg_rating != null ? s.avg_rating : null;
}

// 3점을 중립으로 한 구분. 2.5점 이하는 Ghost Block이 피하는 기준과 같다
export function bandLabel(avg: number | null): string {
  if (avg == null) return "별점 없음";
  return avg >= 3.5 ? "만족도 높음" : avg <= 2.5 ? "만족도 낮음" : "보통";
}

/** "일정 17건 · 별점 14건 평균 4.2점" — 레인 노드 툴팁 */
export function statsText(s: GraphStats): string {
  const avg = avgOf(s);
  return `일정 ${s.events}건 · 별점 ${s.rated}건${avg != null ? ` 평균 ${avg.toFixed(1)}점` : ""}`;
}

// 2026-05-05 → 2026년 5월 5일
export function fullDate(date: string): string {
  const [y, m, d] = date.split("-");
  return `${y}년 ${Number(m)}월 ${Number(d)}일`;
}

export function shortDate(date: string | null): string {
  if (!date) return "";
  const [, m, d] = date.split("-");
  return `${Number(m)}/${Number(d)}`;
}
