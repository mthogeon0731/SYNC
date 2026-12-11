"use client";
// 세그먼트 선택 — 선택 칸 뒤의 슬라이더가 translateX로 따라간다(240ms). 칸 폭·높이는 화면마다 시안 값으로 넘긴다

import type { ReactNode } from "react";

interface Props<T extends string> {
  options: readonly { value: T; label: ReactNode }[];
  value: T;
  onChange: (value: T) => void;
  ariaLabel: string;
  cellWidth: number;
  cellHeight?: number;
  fontSize?: 12 | 13;
}

export default function Segmented<T extends string>({
  options, value, onChange, ariaLabel, cellWidth, cellHeight = 28, fontSize = 13,
}: Props<T>) {
  const index = Math.max(0, options.findIndex((o) => o.value === value));
  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className="relative inline-grid shrink-0 p-[3px] bg-raised border border-line rounded-lg"
      // 바깥 높이 = 칸 높이 + 위아래 padding 3px·테두리 1px
      style={{ gridTemplateColumns: `repeat(${options.length}, ${cellWidth}px)`, height: cellHeight + 8 }}
    >
      <span
        aria-hidden="true"
        className="absolute top-[3px] left-[3px] rounded-md bg-active transition-transform duration-240 ease-ui"
        style={{ width: cellWidth, height: cellHeight, transform: `translateX(${index * cellWidth}px)` }}
      />
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(o.value)}
            className={`relative font-semibold tabular-nums transition-colors duration-150 ${on ? "text-fg" : "text-fg-4 hover:text-fg"}`}
            style={{ fontSize }}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}
