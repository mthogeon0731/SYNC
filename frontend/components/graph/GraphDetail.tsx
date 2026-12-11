"use client";
// 지식 그래프 상세 패널 — 선택한 노드의 통계, 함께 기록된 것, 넛지가 실제로 받는 [근거] 줄

import SatDot from "@/components/ui/SatDot";
import { satColor } from "@/lib/schedule";
import type { GraphLink, GraphNode } from "@/types/graph";
import { SLOT_ORDER, TYPE_LABEL, avgOf, bandLabel, shortDate } from "./graphStyle";

interface Props {
  node: GraphNode | null;
  byId: Map<number, GraphNode>;
  links: GraphLink[];
  onSelect: (id: number) => void;
}

// 백엔드 services/graph.py가 프롬프트에 넣는 줄과 같은 형식
function evidence(node: GraphNode, byId: Map<number, GraphNode>, links: GraphLink[]): { title: string; text: string; note: string } {
  if (node.type === "person") {
    const past = node.rated && node.avg_rating != null
      ? `지난 ${node.events}건 중 별점 ${node.rated}건 평균 ${node.avg_rating.toFixed(1)}점`
      : `지난 ${node.events}건, 별점 기록 없음`;
    return {
      title: "미팅 준비 브리핑에 들어가는 줄",
      text: `- ${node.label}: 이번이 ${node.events + 1}번째 만남 · ${past} · 마지막 ${node.last_date ?? "-"}`,
      note: "다음 미팅 기준 예시입니다. 실제 브리핑은 그 미팅 날짜까지의 기록으로 셉니다.",
    };
  }
  if (node.type === "place") {
    return { title: "넛지 근거", text: "장소는 아직 넛지에 쓰이지 않습니다.", note: "" };
  }
  // 활동 ↔ 시간대: Ghost Block 재배치가 읽는 카테고리 × 시간대 별점 집계
  const lines = links
    .filter((l) => (l.source === node.id || l.target === node.id) && l.rated > 0 && l.avg_rating != null)
    .map((l) => ({ link: l, other: byId.get(l.source === node.id ? l.target : l.source) }))
    .filter((p): p is { link: GraphLink; other: GraphNode } => !!p.other && p.other.type === (node.type === "category" ? "timeslot" : "category"))
    .map(({ link, other }) => {
      const [cat, slot] = node.type === "category" ? [node, other] : [other, node];
      return { cat, slot, link };
    })
    .sort((a, b) => a.cat.label.localeCompare(b.cat.label, "ko") || SLOT_ORDER.indexOf(a.slot.key) - SLOT_ORDER.indexOf(b.slot.key))
    .map(({ cat, slot, link }) => `- ${cat.label} × ${slot.label}: 별점 ${link.rated}건 평균 ${link.avg_rating!.toFixed(1)}점`);
  return {
    title: "Ghost Block 재배치가 읽는 줄",
    text: lines.length ? lines.join("\n") : "별점을 남긴 기록이 쌓이면 이 자리에 근거 줄이 생깁니다.",
    note: lines.length ? "미완료 일정을 다시 배치할 때 이 평균이 높은 시간대를 먼저 고릅니다." : "",
  };
}

export default function GraphDetail({ node, byId, links, onSelect }: Props) {
  if (!node) {
    return (
      <p className="text-[14px] leading-[1.7] text-fg-3">
        노드나 표의 줄을 누르면 어떤 일정과 이어졌는지, 넛지가 그 기록을 어떻게 읽는지 보여 드립니다.
      </p>
    );
  }

  const conns = links
    .filter((l) => l.source === node.id || l.target === node.id)
    .map((l) => ({ link: l, other: byId.get(l.source === node.id ? l.target : l.source) }))
    .filter((c): c is { link: GraphLink; other: GraphNode } => !!c.other)
    .sort((a, b) => b.link.events - a.link.events)
    .slice(0, 6);
  const maxConn = Math.max(1, ...conns.map((c) => c.link.events));
  const avg = avgOf(node);
  const ev = evidence(node, byId, links);

  return (
    <>
      <div className="flex items-center gap-2 text-[13px] text-fg-3">
        <SatDot avg={avg} />
        {TYPE_LABEL[node.type]} · {bandLabel(avg)}
      </div>
      <h2 className="mt-2 text-[20px] font-semibold leading-[1.35] break-words">{node.label}</h2>

      <dl className="grid grid-cols-2 gap-x-4 gap-y-3.5 mt-[18px] py-4 border-y border-line">
        {[
          ["일정", `${node.events}건`],
          ["별점 남긴 일정", `${node.rated}건`],
          ["평균 별점", avg != null ? `${avg.toFixed(1)}점` : "없음"],
          ["마지막", shortDate(node.last_date) || "–"],
        ].map(([label, value]) => (
          <div key={label}>
            <dt className="text-[12px] text-fg-4">{label}</dt>
            <dd className="mt-[3px] text-[17px] font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>

      {conns.length > 0 && (
        <>
          <h3 className="mt-5 mb-2.5 text-[13px] font-medium text-fg-3">함께 기록된 것</h3>
          <div className="flex flex-col gap-2.5">
            {conns.map(({ link, other }) => {
              // 막대 색·평균은 둘이 함께 기록된 일정의 별점 기준
              const linkAvg = avgOf(link);
              return (
                <button key={other.id} type="button" onClick={() => onSelect(other.id)} className="block w-full text-left">
                  <span className="flex justify-between gap-2 text-[13px]">
                    <span className="min-w-0 truncate text-fg">
                      {other.label} <span className="text-fg-4">{TYPE_LABEL[other.type]}</span>
                    </span>
                    <span className="flex-none text-fg-3 tabular-nums">
                      {link.events}건 · {linkAvg != null ? `평균 ${linkAvg.toFixed(1)}점` : "별점 없음"}
                    </span>
                  </span>
                  <span className="block h-1 mt-[5px] rounded-[2px] bg-grid overflow-hidden">
                    <span className="block h-full" style={{ width: `${(link.events / maxConn) * 100}%`, background: satColor(linkAvg) }} />
                  </span>
                </button>
              );
            })}
          </div>
        </>
      )}

      <h3 className="mt-[22px] mb-2 text-[13px] font-medium text-fg-3">{ev.title}</h3>
      <div className="px-3.5 py-3 rounded-lg bg-raised border border-line font-mono text-[13px] leading-[1.65] text-fg-2 whitespace-pre-wrap break-words">
        {ev.text}
      </div>
      {ev.note && <p className="mt-2 text-[12px] leading-[1.6] text-fg-4">{ev.note}</p>}
    </>
  );
}
