"use client";

import { useState, useCallback } from "react";

interface Props {
  task: string;
  setTask: (v: string) => void;
  onAdd: (hourFloat: number, duration: number) => void;
}

const HOURS_12 = Array.from({ length: 12 }, (_, i) => i + 1);
const MINUTES  = [0, 15, 30, 45] as const;
type TimeState  = { ampm: "AM" | "PM"; h12: number; m: number };

const timeToFloat = (t: TimeState) => {
  let h = t.h12;
  if (t.ampm === "PM" && h !== 12) h += 12;
  if (t.ampm === "AM" && h === 12) h = 0;
  return h + t.m / 60;
};

const floatToTime = (f: number): TimeState => {
  const totalM = Math.round(f * 60);
  let h24 = Math.floor(totalM / 60) % 24;
  if (h24 < 0) h24 += 24;
  const m = totalM % 60;
  return { ampm: h24 >= 12 ? "PM" : "AM", h12: h24 % 12 === 0 ? 12 : h24 % 12, m };
};

const getSnappedTimes = () => {
  const now = new Date();
  let h24 = now.getHours();
  const m  = now.getMinutes();
  let snapM = m < 30 ? 30 : (h24 = (h24 + 1) % 24, 0);
  const start: TimeState = { ampm: h24 >= 12 ? "PM" : "AM", h12: h24 % 12 || 12, m: snapM };
  const endH = (h24 + 1) % 24;
  const end:   TimeState = { ampm: endH >= 12 ? "PM" : "AM", h12: endH % 12 || 12, m: snapM };
  return { start, end };
};

const selectClass =
  "bg-transparent outline-none cursor-pointer text-[#E0E0E0] text-sm font-bold [color-scheme:dark]";

export default function QuickAlignment({ task, setTask, onAdd }: Props) {
  const [start, setStart] = useState<TimeState>(() => getSnappedTimes().start);
  const [end,   setEnd]   = useState<TimeState>(() => getSnappedTimes().end);

  const handleStartChange = useCallback(
    (field: keyof TimeState, value: string | number) => {
      setStart((prev) => {
        const next       = { ...prev, [field]: value };
        const oldFloat   = timeToFloat(prev);
        const newFloat   = timeToFloat(next);
        const endFloat   = timeToFloat(end);
        let   dur        = endFloat - oldFloat;
        if (dur < 0) dur += 24;
        if (dur === 0) dur = 1;
        setEnd(floatToTime(newFloat + dur));
        return next;
      });
    },
    [end],
  );

  const handleAdd = useCallback(() => {
    if (!task.trim()) return;
    const s = timeToFloat(start);
    const e = timeToFloat(end);
    let   d = e - s;
    if (d === 0) d = 0.25;
    else if (d < 0) d += 24;
    onAdd(s, d);
    setStart(end);
    setEnd(floatToTime(e + d));
  }, [task, start, end, onAdd]);

  const picker = (
    time: TimeState,
    onChange: (f: keyof TimeState, v: string | number) => void,
    accent: boolean,
  ) => (
    <div className={`flex items-center gap-0.5 ${accent ? "text-[#5EBFB5]" : "text-[#E0E0E0]"}`}>
      <select value={time.ampm} onChange={(e) => onChange("ampm", e.target.value)} className={selectClass} style={accent ? { color: "#5EBFB5" } : {}}>
        <option value="AM">AM</option>
        <option value="PM">PM</option>
      </select>
      <select value={time.h12} onChange={(e) => onChange("h12", Number(e.target.value))} className={selectClass} style={accent ? { color: "#5EBFB5" } : {}}>
        {HOURS_12.map((h) => <option key={h} value={h}>{String(h).padStart(2, "0")}</option>)}
      </select>
      <span className="text-[#5C6478] mx-0.5">:</span>
      <select value={time.m} onChange={(e) => onChange("m", Number(e.target.value))} className={selectClass} style={accent ? { color: "#5EBFB5" } : {}}>
        {MINUTES.map((m) => <option key={m} value={m}>{String(m).padStart(2, "0")}</option>)}
      </select>
    </div>
  );

  return (
    <header className="flex-none shrink-0 bg-[#1A1D28]/60 backdrop-blur-xl border border-white/[0.06] rounded-2xl px-6 py-4">
      <div className="flex items-center gap-5">
        {/* 레이블 */}
        <div className="shrink-0">
          <p className="text-[9px] font-bold text-[#5EBFB5] uppercase tracking-[0.2em] mb-1">Quick Alignment</p>
          <p className="text-[9px] font-bold text-[#5C6478] uppercase tracking-[0.15em]">Time Range</p>
        </div>

        {/* 시간 선택 */}
        <div className="flex items-center gap-2 bg-white/[0.05] border border-white/[0.06] rounded-xl px-4 py-2.5 shrink-0">
          {picker(start, handleStartChange, true)}
          <span className="text-[#5C6478] font-black mx-2">→</span>
          {picker(end, (f, v) => setEnd((prev) => ({ ...prev, [f]: v })), false)}
        </div>

        {/* 활동 입력 */}
        <input
          type="text"
          value={task}
          onChange={(e) => setTask(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && handleAdd()}
          placeholder="어떤 흐름을 계획 중이신가요?"
          className="flex-1 bg-white/[0.04] border border-white/[0.06] rounded-xl px-5 py-2.5 text-sm font-medium text-[#E0E0E0] placeholder:text-[#5C6478] outline-none focus:border-[#5EBFB5]/40 focus:bg-white/[0.06] transition-colors"
        />

        {/* SYNC 버튼 */}
        <button
          onClick={handleAdd}
          className="shrink-0 bg-[#5EBFB5]/15 border border-[#5EBFB5]/35 text-[#5EBFB5] px-6 py-2.5 rounded-xl font-bold text-sm hover:bg-[#5EBFB5]/25 transition-colors active:scale-95"
        >
          SYNC
        </button>
      </div>
    </header>
  );
}
