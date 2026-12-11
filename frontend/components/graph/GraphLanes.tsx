"use client";
// 지식 그래프 레인 보기 — 켜진 유형을 시간대→활동→사람→장소 레인으로 두고, 이웃한 레인의 노드를 함께 기록된 일정 수만큼 굵은 선으로 잇는다

import { useMemo, useState } from "react";
import SatDot from "@/components/ui/SatDot";
import type { GraphLink, GraphNode, GraphNodeType } from "@/types/graph";
import { LANES, avgOf, statsText } from "./graphStyle";

const LW = 200;    // 레인 폭
const GAP = 76;    // 레인 사이
const HEAD = 32;   // 레인 머리 높이
const STEP = 48;   // 노드 간격 (노드 40 + 8)
const TOP_N = 8;   // 레인마다 보이는 노드 수 — 나머지는 '+N개 더'로 표 보기에 넘긴다
const MORE_H = 28; // '+N개 더' 줄 높이

const LEGEND: [number | null, string][] = [[4, "평균 3.5점 이상"], [3, "보통"], [2, "2.5점 이하"], [null, "별점 없음"]];

interface Props {
  nodes: GraphNode[];
  links: GraphLink[];
  types: GraphNodeType[];  // 켜진 유형 (순서는 LANES 기준)
  selectedId: number | null;
  onSelect: (id: number) => void;
  onShowMore: (type: GraphNodeType) => void;
}

export default function GraphLanes({ nodes, links, types, selectedId, onSelect, onShowMore }: Props) {
  const [hoverId, setHoverId] = useState<number | null>(null);

  const { pos, lanes, edges, width, height } = useMemo(() => {
    const pos = new Map<number, { lane: number; row: number }>();
    const lanes = LANES.filter((l) => types.includes(l.type)).map((lane, i) => {
      const all = nodes
        .filter((n) => n.type === lane.type)
        .sort((a, b) => b.events - a.events || a.label.localeCompare(b.label, "ko"));
      const shown = all.slice(0, TOP_N);
      shown.forEach((n, row) => pos.set(n.id, { lane: i, row }));
      return { ...lane, total: all.length, shown, left: i * (LW + GAP) };
    });
    // 선은 이웃한 보이는 레인 사이만 — 왼쪽 노드 오른쪽 가운데 → 오른쪽 노드 왼쪽 가운데
    const edges = links.flatMap((link) => {
      const a = pos.get(link.source);
      const b = pos.get(link.target);
      if (!a || !b || Math.abs(a.lane - b.lane) !== 1) return [];
      const [l, r] = a.lane < b.lane ? [a, b] : [b, a];
      return [{
        link,
        x1: l.lane * (LW + GAP) + LW, y1: HEAD + l.row * STEP + 20,
        x2: r.lane * (LW + GAP),      y2: HEAD + r.row * STEP + 20,
      }];
    });
    const rows = Math.max(1, ...lanes.map((l) => l.shown.length));
    const more = lanes.some((l) => l.total > l.shown.length);
    return {
      pos,
      lanes,
      edges,
      width: lanes.length * LW + (lanes.length - 1) * GAP,
      height: HEAD + rows * STEP + (more ? MORE_H : 0),
    };
  }, [nodes, links, types]);

  // 강조 기준은 마우스를 올린(또는 포커스한) 노드, 없으면 선택한 노드. 그려진 선으로 이어진 노드만 밝게 둔다.
  // 표에서 고른 노드가 레인에 없으면(상위 8개 밖·꺼진 유형) 강조하지 않는다 — 모든 노드가 흐려지기만 한다
  const focusId = hoverId ?? (selectedId != null && pos.has(selectedId) ? selectedId : null);
  const linked = useMemo(() => {
    if (focusId == null) return null;
    const set = new Set<number>([focusId]);
    for (const { link } of edges) {
      if (link.source === focusId) set.add(link.target);
      if (link.target === focusId) set.add(link.source);
    }
    return set;
  }, [focusId, edges]);

  return (
    <>
      <div className="relative" style={{ width, height }}>
        <svg width={width} height={height} className="absolute inset-0 pointer-events-none overflow-visible" aria-hidden="true">
          {edges.map(({ link, x1, y1, x2, y2 }) => {
            const on = focusId != null && (link.source === focusId || link.target === focusId);
            return (
              <path
                key={`${link.source}-${link.target}`}
                d={`M${x1} ${y1} C${x1 + 38} ${y1}, ${x2 - 38} ${y2}, ${x2} ${y2}`}
                fill="none"
                style={{
                  stroke: on ? "var(--accent)" : "var(--fg-4)",
                  strokeWidth: Math.min(6, 1 + link.events * 0.4),
                  opacity: focusId == null ? 0.35 : on ? 0.9 : 0.06,
                  transition: "opacity 160ms",
                }}
              />
            );
          })}
        </svg>

        {lanes.map((lane) => (
          <div key={lane.type} className="absolute top-0 w-[200px]" style={{ left: lane.left }}>
            <div className="h-8 text-[13px]">
              <span className="font-semibold text-fg">{lane.label}</span>
              <span className="text-fg-4 tabular-nums"> {lane.hint} · {lane.total}</span>
            </div>
            {lane.shown.map((n, row) => (
              <button
                key={n.id}
                type="button"
                title={statsText(n)}
                aria-pressed={selectedId === n.id}
                onClick={() => onSelect(n.id)}
                onMouseEnter={() => setHoverId(n.id)}
                onMouseLeave={() => setHoverId(null)}
                onFocus={() => setHoverId(n.id)}
                onBlur={() => setHoverId(null)}
                className={`absolute left-0 w-[200px] h-10 flex items-center gap-2.5 px-3 rounded-[7px] border bg-raised text-left transition-[opacity,border-color] duration-160 ${
                  selectedId === n.id ? "border-accent-line" : "border-line"
                } ${linked && !linked.has(n.id) ? "opacity-35" : ""}`}
                style={{ top: HEAD + row * STEP }}
              >
                <SatDot avg={avgOf(n)} />
                <span className="flex-1 min-w-0 truncate text-[13px] font-medium text-fg">{n.label}</span>
                <span className="text-[12px] text-fg-4 tabular-nums">{n.events}</span>
              </button>
            ))}
            {lane.total > lane.shown.length && (
              <button
                type="button"
                onClick={() => onShowMore(lane.type)}
                className="absolute left-0 text-[13px] text-accent-ink"
                style={{ top: HEAD + lane.shown.length * STEP + 4 }}
              >
                +{lane.total - lane.shown.length}개 더 · 표로 보기
              </button>
            )}
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-x-[18px] gap-y-2 mt-5 text-[12px] text-fg-3">
        {LEGEND.map(([avg, label]) => (
          <span key={label} className="flex items-center gap-1.5">
            <SatDot avg={avg} />
            {label}
          </span>
        ))}
        <span className="text-fg-4">선 두께는 함께 기록된 일정 수, 숫자는 일정 건수</span>
      </div>
    </>
  );
}
