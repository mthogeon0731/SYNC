// 행복 리포트 표시용 순수 함수 — AI 리포트 글을 4줄 표로 나누기, 행복 요인 이름, 지난주 비교 문장. import가 없어 node --test로 바로 검사한다

export interface ReportRow {
  label: string;
  text: string;
}

/**
 * AI 리포트 글 → 표의 줄. 백엔드 [출력 형식](backend/app/routers/reports.py)은
 * 첫 줄(발견)·선택 둘째 줄 + "• 높았던 순간 — …"·"• 에너지가 빠진 순간 — …"·"• 다음 주 한 가지 — …"다.
 * 글머리 앞 줄은 '요약', 글머리는 '—' 앞을 라벨로 쓴다. 글머리가 없으면 '요약' 한 줄에 전체를 넣는다.
 */
export function parseReport(content: string): ReportRow[] {
  const lines = content.split("\n").map((l) => l.trim()).filter(Boolean);
  const summary: string[] = [];
  const rows: ReportRow[] = [];
  for (const line of lines) {
    if (line.startsWith("•")) {
      const body = line.slice(1).trim();
      const m = /^(.+?)\s+[—–]\s+(.+)$/.exec(body);
      rows.push(m ? { label: m[1], text: m[2] } : { label: "", text: body });
    } else if (rows.length) {
      // 글머리 다음 줄로 이어진 문장은 그 글머리에 붙인다
      rows[rows.length - 1].text += ` ${line}`;
    } else {
      summary.push(line);
    }
  }
  if (rows.length === 0) return [{ label: "요약", text: lines.join(" ") }];
  return summary.length ? [{ label: "요약", text: summary.join(" ") }, ...rows] : rows;
}

/** "성취 (ACH)" → "성취" — 영문 약어를 뗀다 */
export function factorLabel(subject: string): string {
  return subject.replace(/\s*\([A-Za-z]+\)\s*$/, "");
}

// 숫자 뒤 조사 — 끝자리 읽기(일·삼·육·칠·팔·십·백 등 받침)면 '과', 이·사·오·구면 '와'
const gwaWa = (n: number) => ([2, 4, 5, 9].includes(Math.abs(n) % 10) ? "와" : "과");

/** 오늘 점수와 지난주 평균(0–100) 비교 문장 */
export function compareLine(today: number, lastWeek: number): string {
  if (today === lastWeek) return `지난주 평균 ${lastWeek}${gwaWa(lastWeek)} 같습니다.`;
  return `지난주 평균 ${lastWeek}보다 ${Math.abs(today - lastWeek)} ${today > lastWeek ? "높습니다" : "낮습니다"}.`;
}
