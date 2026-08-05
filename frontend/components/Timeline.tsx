import { useMemo, useState, useEffect } from "react";
import { Schedule, ScheduleSuggestion } from "@/types/schedule";
import { HOURS } from "@/constants/scheduleData";
import TimelineRow from "./TimelineRow";
import GhostBlock from "./GhostBlock";

interface Props {
  schedules:            Schedule[];
  suggestions:          ScheduleSuggestion[];
  onSelect:             (s: Schedule) => void;
  onRate:               (id: string, rating: number, note?: string) => void;
  onSuggestionAccept:   (suggestion: ScheduleSuggestion, hour: number) => void;
  onSuggestionDismiss:  (originalId: string) => void;
}

export interface LayoutInfo {
  width: number;
  left: number;
}

function buildLayoutMap(schedules: Schedule[]): Record<string, LayoutInfo> {
  const map: Record<string, LayoutInfo> = {};
  if (!schedules.length) return map;

  const sorted = [...schedules].sort((a, b) => a.hour - b.hour || b.duration - a.duration);
  const groups: Schedule[][] = [];
  let group: Schedule[] = [];
  let groupEnd = -Infinity;

  for (const s of sorted) {
    if (s.hour < groupEnd) {
      group.push(s);
      groupEnd = Math.max(groupEnd, s.hour + s.duration);
    } else {
      if (group.length) groups.push(group);
      group = [s];
      groupEnd = s.hour + s.duration;
    }
  }
  if (group.length) groups.push(group);

  for (const grp of groups) {
    const columns: Schedule[][] = [];
    for (const s of grp) {
      const col = columns.find((c) => c[c.length - 1].hour + c[c.length - 1].duration <= s.hour);
      if (col) col.push(s);
      else columns.push([s]);
    }
    columns.forEach((col, idx) => {
      col.forEach((s) => {
        map[String(s.id)] = { width: 100 / columns.length, left: (100 / columns.length) * idx };
      });
    });
  }
  return map;
}

export default function Timeline({ schedules, suggestions, onSelect, onRate, onSuggestionAccept, onSuggestionDismiss }: Props) {
  const layoutMap       = useMemo(() => buildLayoutMap(schedules), [schedules]);
  const schedulesByHour = useMemo(() => {
    const idx: Record<number, Schedule[]> = {};
    for (const s of schedules) (idx[Math.floor(s.hour)] ??= []).push(s);
    return idx;
  }, [schedules]);

  // NOW 마커 위치 (float hour)
  const [nowHour, setNowHour] = useState(() => {
    const n = new Date();
    return n.getHours() + n.getMinutes() / 60;
  });
  useEffect(() => {
    const id = setInterval(() => {
      const n = new Date();
      setNowHour(n.getHours() + n.getMinutes() / 60);
    }, 30_000);
    return () => clearInterval(id);
  }, []);

  const nowTimeStr = (() => {
    const h = Math.floor(nowHour);
    const m = Math.round((nowHour % 1) * 60);
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
  })();

  // 각 행 높이 = h-28 = 7rem → nowHour * 7rem
  const nowTopRem = nowHour * 7;

  return (
    <div className="flex-1 bg-[#1A1D28]/50 backdrop-blur-xl border border-white/[0.06] rounded-2xl overflow-hidden flex flex-col">
      {/* 헤더 */}
      <div className="flex-none px-6 py-3.5 border-b border-white/[0.06] bg-[#1A1D28]/30 flex items-center gap-3 z-30">
        <div className="w-1.5 h-1.5 rounded-full bg-[#5EBFB5]" />
        <span className="text-[10px] font-bold text-[#9098A8] uppercase tracking-[0.2em]">
          24H Timeline
        </span>
        <div className="flex items-center gap-2 ml-2">
          <span className="text-[9px] font-black text-[#5EBFB5] bg-[#5EBFB5]/10 px-2 py-0.5 rounded-full">
            {schedules.length} Blocks
          </span>
          <span className="text-[9px] text-[#5C6478] font-bold">·</span>
          <span className="text-[9px] font-bold text-[#9098A8]">
            {schedules.filter((s) => s.rating && s.rating > 0).length} Done
          </span>
        </div>
      </div>

      {/* 스크롤 영역 */}
      <section className="flex-1 overflow-y-auto relative" style={{ overflowX: "visible" }}>
        {/* NOW 마커 */}
        <div
          className="absolute left-0 right-0 z-30 pointer-events-none flex items-center gap-2"
          style={{ top: `${nowTopRem}rem` }}
        >
          <div className="w-20 shrink-0 flex justify-end pr-1">
            <span className="text-[8px] font-black text-[#5EBFB5] bg-[#5EBFB5]/15 border border-[#5EBFB5]/30 px-2 py-0.5 rounded-full whitespace-nowrap">
              NOW · {nowTimeStr}
            </span>
          </div>
          <div className="flex-1 h-px bg-gradient-to-r from-[#5EBFB5]/60 to-transparent" />
        </div>

        {/* Ghost Block 오버레이 (시간 행과 동일한 좌표계) */}
        {suggestions.map((s) => (
          <GhostBlock
            key={s.original_id}
            suggestion={s}
            onAccept={onSuggestionAccept}
            onDismiss={onSuggestionDismiss}
          />
        ))}

        {/* 시간 행들 */}
        <div className="px-4 pt-1 pb-16">
          {HOURS.map((time, hourInt) => (
            <TimelineRow
              key={time}
              time={time}
              schedules={schedulesByHour[hourInt] ?? []}
              layoutMap={layoutMap}
              onDoubleClick={onSelect}
              onRate={onRate}
            />
          ))}
        </div>
      </section>
    </div>
  );
}
