// 일정 표시용 순수 함수 — 시각·길이 문자열, 메타 한 줄, 만족도 색, 이동 출발 안내, 인사이트 기호 제거
import type { Schedule } from "@/types/schedule";
import type { TravelBlock } from "@/hooks/useTravelBetween";

/** 입력 칸 글자 수 상한 — 서버(backend/app/models/schemas.py)와 같게. 넘는 요청은 서버가 422로 통째 거절해 같이 보낸 변경까지 버려진다 */
export const MAX_LEN = { title: 300, withWho: 200, memo: 2000, address: 300, ratingNote: 1000 } as const;

/** 9.5 → "09:30". 분 단위로 먼저 반올림해야 0.9999… 같은 부동소수 오차가 '00:60'으로 표시되지 않는다 */
export function fmtHour(h: number): string {
  const t = Math.round(h * 60);
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
}

/** 시간 길이(시) → "1시간 30분" · "29분" */
export function durLabel(h: number): string {
  const m = Math.round(h * 60);
  if (m <= 0) return "";
  if (m < 60) return `${m}분`;
  return `${Math.floor(m / 60)}시간${m % 60 ? ` ${m % 60}분` : ""}`;
}

/** 시작까지 남은 시간 → "29분 뒤" (1분 미만이면 "곧 시작") */
export function untilLabel(start: number, now: number): string {
  const m = Math.round((start - now) * 60);
  return m > 0 ? `${durLabel(m / 60)} 뒤` : "곧 시작";
}

/** "14:00–15:00" */
export const timeRange = (s: Schedule) => `${fmtHour(s.hour)}–${fmtHour(s.hour + s.duration)}`;

/** "업무 · 여의도 IFC몰 · 정하윤 심사역" — 빈 값은 건너뛴다 */
export const scheduleMeta = (s: Schedule) => [s.category, s.location, s.withWho].filter(Boolean).join(" · ");

export const isRated = (s: Schedule) => !!s.rating && s.rating > 0;

/** 별점·평균 → 만족도 색(CSS 변수). 3.5 이상 high, 2.5 이하 low, 그 사이·없음은 mid */
export function satColor(r: number | null | undefined): string {
  if (r == null || r <= 0) return "var(--sat-mid)";
  return r >= 3.5 ? "var(--sat-high)" : r <= 2.5 ? "var(--sat-low)" : "var(--sat-mid)";
}

/** 출발까지 남은 분 → 상태. 15분 넘게 남으면 여유, 0~15분이면 곧 출발, 지나면 늦음. short는 한 줄 상자(Calendar)용 */
export function departStatus(minutesLeft: number): { text: string; short: string; tone: "ok" | "soon" | "late" } {
  if (minutesLeft > 15) return { text: "여유 있음", short: "여유 있음", tone: "ok" };
  if (minutesLeft > 0) return { text: `${minutesLeft}분 뒤 출발`, short: `${minutesLeft}분 뒤`, tone: "soon" };
  if (minutesLeft === 0) return { text: "지금 출발하세요", short: "지금 출발", tone: "soon" };
  return { text: `출발 시간이 ${-minutesLeft}분 지났습니다`, short: `${-minutesLeft}분 지남`, tone: "late" };
}

export interface DepartInfo {
  depart: string;   // "13:34"
  mode: string;     // "자차 26분"
  route: string;    // "역삼역 → 여의도 IFC몰" (장소를 모르면 "")
  status: ReturnType<typeof departStatus>;
}

/** 출발 안내 — 앞 일정에서 이동 정보가 있고 아직 시작 전인 오늘 일정만. 그 외는 null */
export function departInfo(
  s: Schedule | null, prev: Schedule | undefined, leg: TravelBlock | null | undefined, nowHour: number | null,
): DepartInfo | null {
  if (!s || !leg || nowHour == null || s.hour <= nowHour) return null;
  return {
    depart: fmtHour(leg.departAt),
    mode: `${leg.label} ${leg.minutes}분`,
    route: prev?.location && s.location ? `${prev.location} → ${s.location}` : "",
    status: departStatus(Math.round((leg.departAt - nowHour) * 60)),
  };
}

/** 인사이트 머리글자(✦·📍 같은 기호·이모지)를 지운 문장 */
export function plainText(s: string): string {
  return s.replace(/✦|\p{Extended_Pictographic}️?/gu, "").replace(/[ \t]{2,}/g, " ").trim();
}
