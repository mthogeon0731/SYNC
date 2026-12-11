"use client";
// 이동 수단 카드(도보·대중교통·자차) — 분·거리(노선)·선호 표시, 누르면 그 수단으로 길찾기. 계산 중이면 자리 상자만 둔다

import { MobilityData, TransportMode } from "@/hooks/useMobility";

interface Props {
  data:     MobilityData | null;
  loading:  boolean;
  chosen:   TransportMode | null;   // 고른 수단 — accent 테두리
  onSelect: (mode: TransportMode) => void;
}

function distance(m: number): string {
  return m >= 1000 ? `${(m / 1000).toFixed(1)}km` : `${m}m`;
}

// 수단마다 분과 아래 줄(거리 또는 노선 요약) — 경로가 없는 수단은 null
const MODES: { key: TransportMode; label: string; pick: (d: MobilityData) => { minutes: number; sub: string } | null }[] = [
  { key: "walk",    label: "도보",     pick: (d) => (d.walking ? { minutes: d.walking.minutes, sub: distance(d.walking.meters) } : null) },
  { key: "transit", label: "대중교통", pick: (d) => (d.transit ? { minutes: d.transit.minutes, sub: d.transit.summary } : null) },
  { key: "drive",   label: "자차",     pick: (d) => (d.driving ? { minutes: d.driving.minutes, sub: distance(d.driving.meters) } : null) },
];

export default function MobilityCard({ data, loading, chosen, onSelect }: Props) {
  if (loading) {
    return (
      <div className="grid grid-cols-3 gap-2" aria-label="이동 시간 계산 중">
        {[0, 1, 2].map((i) => <div key={i} className="h-[86px] rounded-lg bg-raised border border-line animate-breathe" />)}
      </div>
    );
  }
  if (!data) return null;

  const cards = MODES.flatMap((m) => {
    const r = m.pick(data);
    return r ? [{ ...m, ...r }] : [];
  });
  if (cards.length === 0) return null;

  return (
    <div className="grid grid-cols-3 gap-2">
      {cards.map((c) => (
        <button
          key={c.key}
          type="button"
          aria-pressed={c.key === chosen}
          onClick={() => onSelect(c.key)}
          className={`p-3 rounded-lg border text-left transition-colors duration-160 ${
            c.key === chosen ? "bg-accent-tint border-accent-line" : "bg-raised border-line hover:border-line-strong"
          }`}
        >
          <span className="flex justify-between text-[13px] text-fg-3">
            {c.label}
            {c.key === data.preferred_mode && <span className="text-accent-ink">선호</span>}
          </span>
          <span className="block mt-1.5 text-[20px] font-semibold text-fg tabular-nums">{c.minutes}분</span>
          <span className="block mt-0.5 text-[12px] text-fg-4 truncate">{c.sub}</span>
        </button>
      ))}
    </div>
  );
}
