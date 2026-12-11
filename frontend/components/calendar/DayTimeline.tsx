"use client";
// Calendar 24시간 타임라인 — 1시간 64px. 겹치는 일정·제안(Ghost Block)은 열로 나누고, 오늘은 지금 선을 긋는다

import type { Schedule } from "@/types/schedule";
import { assignColumns } from "@/lib/columns";
import { fmtHour, isRated, plainText, satColor, scheduleMeta, timeRange, untilLabel } from "@/lib/schedule";

const H = 64;
const HOURS = Array.from({ length: 24 }, (_, i) => i);

export interface GhostItem {
  id: string;
  start: number;
  duration: number;
  title: string;
  reason: string;
}

interface Props {
  schedules: Schedule[];
  ghosts: GhostItem[];
  endedBefore: number;      // 종료 시각이 이 값(시) 이하면 끝난 일정 — 지난 날 ∞, 미래 날 -∞
  nowHour: number | null;   // 오늘만 — 지금 선
  nextId: string | null;    // 다음 일정 — '29분 뒤'
  activeId: string | null;  // 선택 또는 별점 입력 중
  ratingId: string | null;  // 별점 입력 중
  onClick: (s: Schedule) => void;
  onOpen: (s: Schedule) => void;
  onGhost: (id: string) => void;
}

function RatingChip({ value }: { value: number }) {
  return (
    <span className="flex items-center gap-[5px] text-fg-2 tabular-nums">
      <span className="w-2 h-2 rounded-[2px]" style={{ background: satColor(value) }} />
      {value.toFixed(1)}
    </span>
  );
}

export default function DayTimeline({
  schedules, ghosts, endedBefore, nowHour, nextId, activeId, ratingId, onClick, onOpen, onGhost,
}: Props) {
  // 일정과 제안을 함께 열 배정 — 제안도 겹침 계산에 들어간다
  const items = assignColumns([
    ...schedules.map((s) => ({ kind: "event" as const, key: String(s.id), start: s.hour, end: Math.min(24, s.hour + s.duration), s })),
    ...ghosts.map((g) => ({ kind: "ghost" as const, key: `ghost-${g.id}`, start: g.start, end: Math.min(24, g.start + g.duration), g })),
  ]);
  const heightOf = (it: { start: number; end: number }) => Math.max(18, (it.end - it.start) * H - 2);
  const geo = (it: { start: number; end: number; col: number; cols: number }) => ({
    top: it.start * H + 1,
    height: heightOf(it),
    left: `calc(72px + (100% - 92px) * ${it.col / it.cols})`,
    width: `calc((100% - 92px) / ${it.cols} - 4px)`,
  });

  return (
    <div className="relative h-[1536px] mt-3.5 mb-7">
      {HOURS.map((h) => (
        <div key={h} className="absolute left-[72px] right-5 border-t border-grid" style={{ top: h * H }}>
          <span className="absolute -left-12 -top-[9px] text-[12px] text-fg-4 tabular-nums">{fmtHour(h)}</span>
        </div>
      ))}

      {items.map((it) => {
        if (it.kind === "ghost") {
          const g = it.g;
          return (
            <button
              key={it.key}
              type="button"
              onClick={() => onGhost(g.id)}
              className="absolute rounded-md border border-dashed border-accent-line bg-accent-tint px-3 py-2.5 overflow-hidden text-left"
              style={geo(it)}
            >
              <div className="text-[12px] text-accent-ink tabular-nums">{fmtHour(g.start)}–{fmtHour(g.start + g.duration)} · 제안</div>
              <div className="mt-[3px] text-[14px] font-semibold text-fg truncate">{g.title}</div>
              {g.reason && <div className="mt-1.5 text-[13px] leading-[1.55] text-fg-3 truncate">{plainText(g.reason)}</div>}
            </button>
          );
        }

        const s = it.s;
        const dur = it.end - it.start;
        // 시안 기준(30분 미만 한 줄·45분부터 메타)을 그대로 쓰면 30·45분 블록은 둘째 줄 제목이 칸 밖으로 밀려 안 보이고
        // 메타 줄이 눌려 잘린다 — 줄이 온전히 들어가는 높이로 정한다: 50px(약 48분)부터 두 줄, 62px(1시간)부터 메타
        const oneLine = heightOf(it) < 50;
        const showMeta = heightOf(it) >= 62;
        // 인사이트는 온전히 들어가는 줄 수만큼만 — 75~105분 블록에서 줄이 반쯤 잘리지 않게
        const insightLines = dur >= 2 ? 2 : dur >= 1.5 ? 1 : 0;
        // AI 분석 중인 임시 블록 — 서버에 없는 id라 고르거나 열 수 없다
        const temp = it.key.startsWith("temp-");
        const done = it.end <= endedBefore;
        const active = activeId === it.key;
        const rating = ratingId === it.key;
        const rated = isRated(s);
        const tone = active
          ? "bg-accent-tint border-accent-line"
          : done ? "bg-block-done border-block-done-line" : "bg-block border-block-line";
        const titleColor = done && !active ? "text-fg-3" : "text-fg";
        const chip = rated && !rating ? <RatingChip value={s.rating!} /> : null;
        const needs = done && !rated && !rating && !temp ? <span className="font-semibold text-accent-ink">평가하기</span> : null;
        const meta = temp ? "분석 중…" : scheduleMeta(s);
        const insight = temp ? "" : plainText(s.insight ?? "");

        return (
          <button
            key={it.key}
            type="button"
            title={s.title}
            onClick={() => { if (!temp) onClick(s); }}
            onDoubleClick={() => { if (!temp) onOpen(s); }}
            className={`absolute rounded-md border overflow-hidden text-left flex flex-col transition-colors duration-160 ${tone} ${
              oneLine ? "justify-center px-2.5" : "px-3 py-2"
            } ${temp ? "cursor-default" : ""}`}
            style={geo(it)}
          >
            {oneLine ? (
              // 짧은 일정 — 한 줄: 제목 + 시간 범위 + 오른쪽 별점
              <div className="flex items-center justify-between gap-2 text-[12px] whitespace-nowrap">
                <span className="min-w-0 truncate">
                  <span className={`font-medium ${titleColor}`}>{s.title}</span>
                  <span className="ml-1.5 text-fg-4 tabular-nums">{timeRange(s)}</span>
                </span>
                {chip ?? needs}
              </div>
            ) : (
              <>
                {/* 줄 높이를 정해 두어(14·18·14px) 1시간 블록(안쪽 44px)에 세 줄이 눌리지 않고 들어간다 */}
                <div className="flex items-center justify-between gap-2 text-[12px] leading-[14px] whitespace-nowrap">
                  <span className="text-fg-4 tabular-nums">{timeRange(s)}</span>
                  {chip ?? needs ?? (nextId === it.key && nowHour != null && (
                    <span className="text-accent-ink">{untilLabel(s.hour, nowHour)}</span>
                  ))}
                </div>
                <div className={`mt-0.5 text-[14px] font-medium leading-[18px] truncate ${titleColor}`}>{s.title}</div>
                {showMeta && meta && <div className="text-[12px] leading-[14px] text-fg-4 truncate">{meta}</div>}
                {insightLines > 0 && insight && (
                  <div className="mt-1.5 text-[13px] leading-[1.55] text-fg-3 line-clamp-2" style={{ WebkitLineClamp: insightLines }}>
                    {insight}
                  </div>
                )}
              </>
            )}
          </button>
        );
      })}

      {nowHour != null && (
        <div className="absolute left-16 right-5 border-t border-accent pointer-events-none" style={{ top: nowHour * H }}>
          <span className="absolute -left-[52px] -top-[9px] px-1 bg-bg text-[12px] font-semibold text-accent-ink tabular-nums">
            {fmtHour(nowHour)}
          </span>
        </div>
      )}
    </div>
  );
}
