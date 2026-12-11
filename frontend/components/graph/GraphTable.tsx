"use client";
// 지식 그래프 표 보기 — 모든 노드의 일정·별점·평균·마지막 날짜를 정렬해 본다. 줄을 누르면 상세 패널에 연다

import { useState } from "react";
import SatDot from "@/components/ui/SatDot";
import type { GraphNode } from "@/types/graph";
import { TYPE_LABEL, avgOf, shortDate } from "./graphStyle";

type SortKey = "type" | "label" | "events" | "rated" | "avg_rating" | "last_date";

const COLUMNS: { key: SortKey; label: string; right?: boolean }[] = [
  { key: "type",       label: "유형" },
  { key: "label",      label: "이름" },
  { key: "events",     label: "일정",   right: true },
  { key: "rated",      label: "별점",   right: true },
  { key: "avg_rating", label: "평균",   right: true },
  { key: "last_date",  label: "마지막", right: true },
];

const GRID = "grid grid-cols-[90px_minmax(0,1fr)_80px_80px_90px_80px] gap-3 items-center";

interface Props {
  nodes: GraphNode[];
  selectedId: number | null;
  onSelect: (id: number) => void;
}

export default function GraphTable({ nodes, selectedId, onSelect }: Props) {
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "events", desc: true });

  const value = (n: GraphNode, key: SortKey) =>
    key === "type" ? TYPE_LABEL[n.type] : key === "avg_rating" ? avgOf(n) : n[key];
  const rows = [...nodes].sort((a, b) => {
    const va = value(a, sort.key);
    const vb = value(b, sort.key);
    if (va == null) return vb == null ? 0 : 1;  // 값 없음은 늘 아래로
    if (vb == null) return -1;
    const cmp = typeof va === "number" && typeof vb === "number" ? va - vb : String(va).localeCompare(String(vb), "ko");
    return sort.desc ? -cmp : cmp;
  });

  return (
    <div className="max-w-[900px]">
      <div className={`${GRID} px-3 pb-2.5 border-b border-line-strong`}>
        {COLUMNS.map((c) => {
          const active = sort.key === c.key;
          return (
            <button
              key={c.key}
              type="button"
              // 같은 열은 방향만 바꾸고, 새 열은 글자 열이면 오름차순·숫자 열이면 내림차순부터
              onClick={() => setSort({ key: c.key, desc: active ? !sort.desc : !!c.right })}
              className={`text-[13px] font-semibold ${c.right ? "text-right" : "text-left"} ${active ? "text-fg" : "text-fg-3"}`}
            >
              {c.label}
              {active && (sort.desc ? " ↓" : " ↑")}
            </button>
          );
        })}
      </div>
      {rows.map((n) => {
        const avg = avgOf(n);
        return (
          <button
            key={n.id}
            type="button"
            aria-pressed={selectedId === n.id}
            onClick={() => onSelect(n.id)}
            className={`${GRID} w-full px-3 py-[11px] border-b border-line text-[14px] text-left transition-colors duration-150 ${
              selectedId === n.id ? "bg-accent-tint" : "hover:bg-hover"
            }`}
          >
            <span className="text-[13px] text-fg-3">{TYPE_LABEL[n.type]}</span>
            <span className="font-medium text-fg truncate">{n.label}</span>
            <span className="text-right text-fg-2 tabular-nums">{n.events}</span>
            <span className="text-right text-fg-2 tabular-nums">{n.rated}</span>
            <span className="flex items-center justify-end gap-[7px] text-fg-2 tabular-nums">
              <SatDot avg={avg} size={9} />
              {avg != null ? avg.toFixed(1) : "–"}
            </span>
            <span className="text-right text-fg-3 tabular-nums">{shortDate(n.last_date) || "–"}</span>
          </button>
        );
      })}
      {rows.length === 0 && <p className="px-3 py-6 text-[14px] text-fg-3">맞는 항목이 없습니다.</p>}
    </div>
  );
}
