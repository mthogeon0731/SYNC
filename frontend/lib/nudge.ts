// 넛지 본문 해석 — 미팅 준비(👤·🧠·⚡ 줄)와 회복(고정 문장)을 화면의 행동 문장·항목 줄로 나눈다. import가 없어 node --test로 바로 검사한다

export interface NudgeView {
  kind: "미팅 준비" | "회복";
  /** 맨 위 행동 문장 — 줄을 나눌 수 없는 본문이면 본문 전체 */
  action: string;
  rows: { label: string; value: string }[];
  /** 항목으로 나누지 못한 나머지 줄 */
  rest: string[];
  /** 기록 탭 제목 후보(회복만) */
  head?: string;
  /** 회복 블록 시작 시각(시) — '휴식 보기'가 그 블록을 찾는 데 쓴다 */
  restStart?: number;
}

// 백엔드 미팅 준비 프롬프트의 출력 형식(backend/app/services/ai.py [출력 형식])과 같은 순서
const PREP_ROWS: [string, string][] = [["👤", "상대"], ["🧠", "지난 만남"], ["⚡", "오늘 확인"]];
// 백엔드 회복 넛지 고정 문장(backend/app/core/scheduler.py run_recovery_check_job)
const RECOVERY = /^(\d{2}:\d{2}) '(.+?)'부터 '(.+?)'까지 (\d+)건이 쉬는 시간 없이 이어졌습니다\. (\d{2}):(\d{2})부터 (\d+)분을 휴식으로 막아 두었습니다\.$/;

const hhmm = (h: number) => {
  const t = Math.round(h * 60);
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
};

export function parseNudge(type: string, content: string): NudgeView {
  const text = content.trim();

  if (type === "recovery") {
    const m = RECOVERY.exec(text);
    if (!m) return { kind: "회복", action: text, rows: [], rest: [] };
    const [, firstAt, first, last, count, h, min, minutes] = m;
    const start = Number(h) + Number(min) / 60;
    return {
      kind: "회복",
      action: `${count}건이 쉬는 시간 없이 이어져서 ${h}:${min}부터 ${minutes}분을 휴식으로 막아 두었습니다.`,
      rows: [
        { label: "이어진 일정", value: `${firstAt} ${first}부터 ${last}까지 ${count}건` },
        { label: "추가한 블록", value: `${h}:${min}–${hhmm(start + Number(minutes) / 60)} 회복 휴식` },
      ],
      rest: [],
      head: `연속 일정 ${count}건 뒤 ${minutes}분 휴식`,
      restStart: start,
    };
  }

  const lines = text.split("\n").map((l) => l.trim()).filter(Boolean);
  const rows: NudgeView["rows"] = [];
  const plain: string[] = [];
  for (const line of lines) {
    const hit = PREP_ROWS.find(([mark]) => line.startsWith(mark));
    if (!hit) {
      plain.push(line);
      continue;
    }
    // 이모지 뒤 변형 선택자(U+FE0F)와 '오늘:' 접두어는 라벨이 대신하므로 뗀다
    let value = line.slice(hit[0].length).replace(/^️/, "").trim();
    if (hit[1] === "오늘 확인") value = value.replace(/^오늘\s*:\s*/, "");
    rows.push({ label: hit[1], value });
  }
  // 항목 줄이 하나도 없으면 본문 전체를 문단 하나로 보여 준다
  if (rows.length === 0) return { kind: "미팅 준비", action: text, rows, rest: [] };
  return { kind: "미팅 준비", action: plain[0] ?? "", rows, rest: plain.slice(1) };
}
