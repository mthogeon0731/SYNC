"use client";

import { MobilityData, TransportMode } from "@/hooks/useMobility";

interface Props {
  data:         MobilityData | null;
  loading:      boolean;
  onSelectMode: (mode: string) => void;
}

const MODES: { key: TransportMode; label: string; icon: string }[] = [
  { key: "walk",    label: "도보",     icon: "🚶" },
  { key: "transit", label: "대중교통", icon: "🚇" },
  { key: "drive",   label: "자차",     icon: "🚗" },
];

function fmt(m: number): string {
  return m >= 1000 ? `${(m / 1000).toFixed(1)}km` : `${m}m`;
}

export default function MobilityCard({ data, loading, onSelectMode }: Props) {
  if (loading) {
    return (
      <div className="grid grid-cols-3 gap-3 animate-pulse">
        {[0, 1, 2].map((i) => (
          <div key={i} className="h-28 bg-white/[0.04] rounded-2xl border border-white/[0.06]" />
        ))}
      </div>
    );
  }

  if (!data) return null;

  const preferred = data.preferred_mode;
  const hasAny    = data.walking || data.transit || data.driving;
  if (!hasAny) return null;

  return (
    <div className="grid grid-cols-3 gap-3">
      {MODES.map(({ key, label, icon }) => {
        const result =
          key === "walk"    ? data.walking
          : key === "transit" ? data.transit
          : data.driving;
        if (!result) return null;

        const isPreferred = key === preferred;
        const minutes     = result.minutes;
        const sub =
          key === "transit"
            ? (result as { summary: string }).summary
            : fmt((result as { meters: number }).meters);

        return (
          <button
            key={key}
            onClick={() => onSelectMode(key)}
            className={`
              relative flex flex-col items-center justify-center gap-1.5
              py-4 px-3 rounded-2xl border transition-all duration-200 group
              ${isPreferred
                ? "bg-[#5EBFB5]/[0.1] border-[#5EBFB5]/40 shadow-[0_0_16px_rgba(94,191,181,0.1)]"
                : "bg-white/[0.03] border-white/[0.07] hover:bg-white/[0.06] hover:border-white/[0.12]"
              }
            `}
          >
            {/* 선호 수단 배지 */}
            {isPreferred && (
              <span className="absolute -top-2.5 left-1/2 -translate-x-1/2 text-[8px] font-black text-[#5EBFB5] bg-[#5EBFB5]/15 border border-[#5EBFB5]/30 px-2 py-0.5 rounded-full uppercase tracking-wider whitespace-nowrap">
                Preferred
              </span>
            )}

            {/* 아이콘 */}
            <span className="text-2xl leading-none">{icon}</span>

            {/* 소요 시간 (핵심 정보) */}
            <span className={`text-2xl font-black leading-none tabular-nums ${
              isPreferred ? "text-[#5EBFB5]" : "text-[#E0E0E0]"
            }`}>
              {minutes}<span className="text-sm font-bold ml-0.5">분</span>
            </span>

            {/* 거리 / 경로 요약 */}
            {sub && (
              <span className={`text-[9px] font-medium truncate max-w-full px-1 leading-tight text-center ${
                isPreferred ? "text-[#5EBFB5]/70" : "text-[#5C6478]"
              }`}>
                {sub}
              </span>
            )}

            {/* 수단명 */}
            <span className={`text-[9px] font-black uppercase tracking-wider ${
              isPreferred ? "text-[#5EBFB5]/80" : "text-[#5C6478]"
            }`}>
              {label}
            </span>
          </button>
        );
      })}
    </div>
  );
}
