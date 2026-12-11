// 날짜 문자열(YYYY-MM-DD) 계산 — 로컬 자정 기준이라 월말·연말도 Date가 넘겨 준다
const pad = (n: number) => String(n).padStart(2, "0");

export const ymd = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

export function addDays(date: string, n: number): string {
  const d = new Date(`${date}T00:00:00`);
  d.setDate(d.getDate() + n);
  return ymd(d);
}

/** 그 날짜가 속한 주의 월요일 */
export function mondayOf(date: string): string {
  const day = new Date(`${date}T00:00:00`).getDay();
  return addDays(date, -((day + 6) % 7));
}
