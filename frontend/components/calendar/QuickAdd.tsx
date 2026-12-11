"use client";
// Calendar 빠른 추가 줄 — 시작·종료(15분 단위)와 문장을 받아 기존 AI 파싱으로 일정을 만든다

import { useState } from "react";
import Button from "@/components/ui/Button";
import { durLabel, fmtHour, MAX_LEN } from "@/lib/schedule";

// 00:00–24:00, 15분 단위
const STEPS = Array.from({ length: 97 }, (_, i) => i / 4);

// 기본값 — 지금 다음 30분 단위부터 1시간 (늦은 밤이면 23:00–24:00)
function initialRange() {
  const d = new Date();
  const start = Math.min(23, Math.ceil((d.getHours() + d.getMinutes() / 60) * 2) / 2);
  return { start, end: Math.min(24, start + 1) };
}

const selectBase = "h-[34px] px-2 border border-line rounded-md bg-bg text-[14px] font-semibold tabular-nums outline-none cursor-pointer";

interface Props {
  text: string;
  onText: (v: string) => void;
  // true: 만들었다 / "busy": 서버가 한도·과부하로 거절했다(잠시 뒤 그대로 다시) / false: 그 밖의 실패
  onAdd: (start: number, duration: number) => Promise<boolean | "busy">;
}

export default function QuickAdd({ text, onText, onAdd }: Props) {
  const [range, setRange] = useState(initialRange);
  const [failed, setFailed] = useState<false | "busy" | "error">(false);

  const add = async () => {
    if (!text.trim()) return;
    const prev = range;
    const dur = prev.end - prev.start;
    setFailed(false);
    // 다음 칸 — 직전 종료부터 같은 길이
    setRange({ start: Math.min(23.75, prev.end), end: Math.min(24, prev.end + dur) });
    const result = await onAdd(prev.start, dur);
    if (result !== true) {
      // 입력 문장은 훅이 되살린다 — 시간도 원래 칸으로 돌려 그대로 다시 시도할 수 있게
      setRange(prev);
      setFailed(result === "busy" ? "busy" : "error");
    }
  };

  return (
    <>
      <div className="mx-8 mt-4 flex items-center gap-2 pl-2 pr-1.5 py-1.5 border border-line rounded-[10px] bg-raised">
        <select
          aria-label="시작 시각"
          value={range.start}
          // 시작을 바꾸면 길이를 유지한 채 종료가 따라간다
          onChange={(e) => {
            const start = Number(e.target.value);
            setRange((r) => ({ start, end: Math.min(24, start + (r.end - r.start)) }));
          }}
          className={`${selectBase} text-accent-ink`}
        >
          {STEPS.filter((h) => h < 24).map((h) => <option key={h} value={h}>{fmtHour(h)}</option>)}
        </select>
        <span className="text-fg-4">→</span>
        <select
          aria-label="종료 시각"
          value={range.end}
          onChange={(e) => setRange((r) => ({ ...r, end: Math.max(r.start + 0.25, Number(e.target.value)) }))}
          className={`${selectBase} text-fg`}
        >
          {/* 종료는 시작 + 15분보다 앞설 수 없다 */}
          {STEPS.filter((h) => h > range.start).map((h) => <option key={h} value={h}>{fmtHour(h)}</option>)}
        </select>
        <span className="min-w-14 text-[13px] text-fg-4">{durLabel(range.end - range.start)}</span>
        <input
          value={text}
          maxLength={MAX_LEN.title}
          onChange={(e) => {
            onText(e.target.value);
            if (failed) setFailed(false);
          }}
          // 한글 IME 조합 중 Enter는 무시해야 마지막 음절로 일정이 한 번 더 생기지 않는다
          onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) add(); }}
          aria-label="일정 문장"
          placeholder="어떤 일정인가요? 예: 강남에서 투자 미팅"
          className="flex-1 min-w-0 h-[34px] px-2.5 bg-transparent text-[14px] text-fg outline-none"
        />
        <Button variant="primary" onClick={add} className="h-[34px] px-[18px]">
          추가
        </Button>
      </div>
      {failed && (
        <p role="alert" className="mx-8 mt-2 text-[13px] text-danger">
          {failed === "busy"
            ? "지금 요청이 많아 일정을 만들지 못했습니다. 잠시 후 다시 시도해 주세요."
            : "일정을 만들지 못했습니다. 문장을 조금 바꿔 다시 시도해 주세요."}
        </p>
      )}
    </>
  );
}
