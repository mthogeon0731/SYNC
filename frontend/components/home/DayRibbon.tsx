"use client";
// Home 가로 타임라인 — 하루를 화면 폭 띠 하나에 그리고, 아래 레인에 일정별 별점 막대와 '평가' 칸을 둔다

import type { CSSProperties } from "react";
import type { Schedule } from "@/types/schedule";
import type { TravelMap } from "@/hooks/useTravelBetween";
import { fmtHour, isRated, satColor, untilLabel } from "@/lib/schedule";

// 마지막 시각 라벨이 들어갈 꼬리 여백(시간 단위) — 시안 1376px = 13시간 × 104px + 24px
const TAIL = 24 / 104;

interface Props {
  schedules: Schedule[];      // 시작 시각 순
  endedBefore: number;        // 종료 시각이 이 값(시) 이하면 끝난 일정 — 지난 날 ∞, 미래 날 -∞
  nowHour: number | null;     // 오늘만 — 지금 선
  nextId: string | null;      // 다음 일정 — 블록 아래 '29분 뒤'
  activeId: string | null;    // 선택 또는 별점 입력 중인 일정
  ratingId: string | null;    // 별점 입력 중인 일정
  travel: TravelMap;
  onClick: (s: Schedule) => void;
  onOpen: (s: Schedule) => void;
  onRate: (s: Schedule) => void;
}

export default function DayRibbon({
  schedules, endedBefore, nowHour, nextId, activeId, ratingId, travel, onClick, onOpen, onRate,
}: Props) {
  // 기본 08:00–21:00, 일정이 범위를 벗어나면 그 시각까지 늘린다
  const startH = Math.min(8, ...schedules.map((s) => Math.floor(s.hour)));
  const endH = Math.max(21, ...schedules.map((s) => Math.ceil(Math.min(24, s.hour + s.duration))));
  const unit = 100 / (endH - startH + TAIL); // 1시간 = 영역 폭의 unit%
  const at = (h: number) => `${(h - startH) * unit}%`;
  const box = (from: number, to: number): CSSProperties => ({
    left: `calc(${at(from)} + 1px)`,
    width: `calc(${(to - from) * unit}% - 3px)`,
  });
  const hours = Array.from({ length: endH - startH + 1 }, (_, i) => startH + i);

  return (
    <div className="relative h-[196px] max-w-[1376px]">
      {hours.map((h) => (
        <div key={h} className="absolute top-0 h-[176px] border-l border-grid" style={{ left: at(h) }}>
          <span className="absolute left-1.5 top-0 text-[12px] text-fg-4 tabular-nums">{fmtHour(h)}</span>
        </div>
      ))}
      <div className="absolute inset-x-0 top-[176px] border-t border-line-strong" />
      <span className="absolute right-0 top-[182px] text-[12px] text-fg-4">아래 막대는 일정별 별점, 가장 높을 때 5점</span>

      {schedules.length === 0 && (
        <div className="absolute inset-x-0 top-6 h-[88px] flex items-center justify-center text-[14px] text-fg-4 border border-dashed border-line-strong rounded-lg">
          이 날짜에 등록된 일정이 없습니다.
        </div>
      )}

      {/* 이동 블록 — 좌표가 있는 연속 일정 사이. 출발 시각(앞 일정이 그보다 늦게 끝나면 끝난 시각)부터 다음 일정 시작까지 */}
      {schedules.map((s, i) => {
        const t = travel[String(s.id)];
        const prev = schedules[i - 1];
        if (!t || !prev) return null;
        const from = Math.max(t.departAt, prev.hour + prev.duration);
        if (from >= s.hour) return null;
        const route = prev.location && s.location ? ` · ${prev.location} → ${s.location}` : "";
        return (
          <div
            key={`travel-${s.id}`}
            title={`${t.label} ${t.minutes}분${route}`}
            className="absolute top-6 h-[92px] border border-dashed border-accent-line rounded-md"
            style={box(from, s.hour)}
          />
        );
      })}

      {schedules.map((s) => {
        const id = String(s.id);
        const end = Math.min(24, s.hour + s.duration);
        const dur = end - s.hour;
        const done = end <= endedBefore;
        const active = activeId === id;
        const rating = ratingId === id;
        const rated = isRated(s);
        const wide = dur >= 0.75;           // 45분 이상: 시각 + 제목 2줄 (+ 다음 일정이면 'N분 뒤')
        const mid = dur >= 0.4 && !wide;    // 24~45분: 시각 + 제목 4줄(12px), 그보다 짧으면 툴팁만
        const tone = active
          ? "bg-accent-tint border-accent-line"
          : done ? "bg-block-done border-block-done-line" : "bg-block border-block-line";
        const titleColor = done && !active ? "text-fg-3" : "text-fg";

        return (
          <div key={id}>
            <button
              type="button"
              title={s.title}
              onClick={() => onClick(s)}
              onDoubleClick={() => onOpen(s)}
              className={`absolute top-6 h-[92px] rounded-md border overflow-hidden text-left flex flex-col gap-[3px] transition-colors duration-160 ${tone} ${wide ? "px-2.5 py-[9px]" : "px-[7px] py-2"}`}
              style={box(s.hour, end)}
            >
              {(wide || mid) && <span className="flex-none text-[12px] text-fg-4 tabular-nums">{fmtHour(s.hour)}</span>}
              {wide && <span className={`flex-none text-[13px] font-medium leading-[1.35] line-clamp-2 ${titleColor}`}>{s.title}</span>}
              {mid && <span className={`text-[12px] leading-[1.35] line-clamp-4 ${titleColor}`}>{s.title}</span>}
              {wide && nextId === id && nowHour != null && (
                <span className="mt-auto text-[12px] text-accent-ink">{untilLabel(s.hour, nowHour)}</span>
              )}
            </button>

            {rated && !rating && (
              <button
                type="button"
                title={`${s.title} · 별점 ${s.rating!.toFixed(1)}`}
                onClick={() => onRate(s)}
                className="absolute top-[124px] h-[52px] flex flex-col justify-end items-center gap-[3px]"
                style={box(s.hour, end)}
              >
                <span className="text-[12px] font-semibold text-fg-2 tabular-nums">{s.rating!.toFixed(1)}</span>
                {/* 높이 = 별점/5 × 34px(최소 4). 처음 나타날 때도 0에서 자라도록 @starting-style(starting:)을 쓴다 */}
                <span
                  className="block shrink-0 w-full h-(--bar-h) starting:h-0 rounded-t-[3px] transition-[height] duration-320 ease-ui"
                  style={{ "--bar-h": `${Math.max(4, (s.rating! / 5) * 34)}px`, background: satColor(s.rating) } as CSSProperties}
                />
              </button>
            )}
            {done && (!rated || rating) && (
              <button
                type="button"
                title={`${s.title} 평가하기`}
                onClick={() => onRate(s)}
                className="absolute top-[142px] h-[34px] border border-dashed border-accent-line border-b-0 rounded-t bg-accent-tint text-[12px] font-semibold text-accent-ink overflow-hidden whitespace-nowrap"
                style={box(s.hour, end)}
              >
                {dur >= 0.4 && (rating ? "평가 중" : "평가")}
              </button>
            )}
          </div>
        );
      })}

      {nowHour != null && schedules.length > 0 && nowHour >= startH && nowHour <= endH && (
        <div className="absolute top-[18px] h-[158px] border-l border-accent pointer-events-none" style={{ left: at(nowHour) }}>
          <span className="absolute -left-[18px] top-full mt-1 text-[12px] font-semibold text-accent-ink tabular-nums">{fmtHour(nowHour)}</span>
        </div>
      )}
    </div>
  );
}
