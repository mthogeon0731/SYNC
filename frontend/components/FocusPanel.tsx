"use client";
// 고른 일정 패널(Home 가운데 열·Calendar 오른쪽 패널 공용) — 제목·메타·출발 안내·인사이트, 끝난 일정이면 별점 입력

import type { Schedule } from "@/types/schedule";
import Button from "@/components/ui/Button";
import RatingInput from "@/components/ui/RatingInput";
import { isRated, plainText, scheduleMeta, timeRange, type DepartInfo } from "@/lib/schedule";

const TONE = { ok: "text-accent-ink", soon: "text-warn", late: "text-danger" } as const;

// 시안의 두 화면 차이 — Calendar는 폭이 좁아 제목·인사이트가 한 단계 작고, 출발 안내가 한 줄 상자다
const LOOK = {
  home: { title: "text-[21px] leading-[1.35]", close: "다음 일정으로", insight: "mt-[18px] text-[15px]", gap: "mt-5" },
  calendar: { title: "text-[19px] leading-[1.4]", close: "닫기", insight: "mt-4 text-[14px]", gap: "mt-[18px]" },
} as const;

interface Props {
  variant: keyof typeof LOOK;
  schedule: Schedule | null;
  selected: boolean;     // 사용자가 고른 일정 — 닫기('다음 일정으로') 버튼
  rating: boolean;       // 별점 입력 중
  ended: boolean;
  until: string;         // 예정이면 "29분 뒤", 아니면 ""
  travel: DepartInfo | null;
  onClose: () => void;
  onRate: () => void;
  onSaveRating: (rating: number, note: string) => void;
  onCancelRating: () => void;
  onOpen: () => void;
}

export default function FocusPanel({
  variant, schedule: s, selected, rating, ended, until, travel, onClose, onRate, onSaveRating, onCancelRating, onOpen,
}: Props) {
  if (!s) return <p className="text-[14px] leading-[1.7] text-fg-3">남은 일정이 없습니다.</p>;
  const look = LOOK[variant];
  const meta = scheduleMeta(s);
  const insight = plainText(s.insight ?? "");

  return (
    <div>
      <div className="flex justify-between gap-4 items-start">
        <h2 className={`font-semibold tracking-[-0.01em] text-pretty ${look.title}`}>{s.title}</h2>
        {selected && (
          <Button variant="text" onClick={onClose} className="flex-none pt-1 text-[13px]">
            {look.close}
          </Button>
        )}
      </div>
      <div className="mt-2 text-[14px] text-fg-3 tabular-nums">
        {timeRange(s)}
        {meta && ` · ${meta}`}
        {until && <span className="text-accent-ink"> · {until}</span>}
      </div>

      {travel && variant === "home" && (
        <div className="mt-[18px] flex items-center justify-between gap-3 px-3.5 py-3 border border-dashed border-accent-line rounded-lg">
          <span className="text-[14px] text-fg-2 tabular-nums">
            {travel.depart} 출발 · {travel.mode}
            {travel.route && ` · ${travel.route}`}
          </span>
          <span className={`text-[13px] whitespace-nowrap ${TONE[travel.status.tone]}`}>{travel.status.text}</span>
        </div>
      )}
      {travel && variant === "calendar" && (
        <div className="mt-4 px-3.5 py-3 border border-dashed border-accent-line rounded-lg text-[14px] text-fg-2 tabular-nums">
          {travel.depart} 출발 · {travel.mode}
          <span className={TONE[travel.status.tone]}> · {travel.status.short}</span>
        </div>
      )}

      {rating ? (
        <div className={look.gap}>
          <RatingInput stacked={variant === "calendar"} onSave={onSaveRating} onCancel={onCancelRating} />
        </div>
      ) : (
        insight && <p className={`leading-[1.75] text-fg-2 text-pretty ${look.insight}`}>{insight}</p>
      )}

      <div className={`flex gap-2 ${look.gap}`}>
        {ended && !rating && (
          <Button variant="tint" onClick={onRate} className="h-9 px-4 tabular-nums">
            {isRated(s) ? `★ ${s.rating!.toFixed(1)} · 고치기` : "별점 남기기"}
          </Button>
        )}
        <Button variant="ghost" onClick={onOpen} className="h-9 px-3.5">
          자세히 보기
        </Button>
      </div>
      {variant === "calendar" && <p className="mt-3.5 text-[12px] text-fg-4">블록을 두 번 누르면 바로 상세가 열립니다.</p>}
    </div>
  );
}
