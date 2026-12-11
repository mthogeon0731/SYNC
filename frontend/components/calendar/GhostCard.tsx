"use client";
// Calendar 오른쪽 고스트 카드 — 어제 끝내지 못한 일의 재배치 제안을 수락·시간 바꾸기·숨기기

import type { ScheduleSuggestion } from "@/types/schedule";
import Button from "@/components/ui/Button";
import { durLabel, fmtHour, plainText } from "@/lib/schedule";

// '시작' 고르기 — 08:00–21:00, 30분 단위
const STARTS = Array.from({ length: 27 }, (_, i) => 8 + i / 2);

interface Props {
  suggestion: ScheduleSuggestion;
  start: number;          // 지금 고른 시작 시각(시간 바꾸기 전에는 추천 시각)
  editing: boolean;
  busy: boolean;          // 수락 요청 중 — 두 번 눌러 일정이 두 개 생기지 않게 막는다
  onStart: (hour: number) => void;
  onToggleEdit: () => void;
  onAccept: () => void;
  onHide: () => void;
}

export default function GhostCard({ suggestion: g, start, editing, busy, onStart, onToggleEdit, onAccept, onHide }: Props) {
  // 추천 시각이 30분 단위 밖이면 그 값도 목록에 넣는다 — 없으면 select가 첫 옵션을 보여 준다
  const options = (STARTS.includes(start) ? STARTS : [...STARTS, start].sort((a, b) => a - b))
    .filter((h) => h === start || h + g.duration <= 24);

  return (
    <div id={`ghost-card-${g.original_id}`} className="mt-7 p-[18px] border border-dashed border-accent-line rounded-[10px] bg-accent-tint">
      <div className="text-[15px] font-semibold">{g.title}</div>
      <div className="mt-1 text-[13px] text-accent-ink tabular-nums">
        {fmtHour(start)}–{fmtHour(start + g.duration)} · {durLabel(g.duration)} 제안
      </div>
      {g.reason && <p className="mt-2.5 text-[14px] leading-[1.7] text-fg-2 text-pretty">{plainText(g.reason)}</p>}
      {editing && (
        <label className="flex items-center gap-2 mt-3">
          <span className="text-[13px] text-fg-3">시작</span>
          <select
            value={start}
            onChange={(e) => onStart(Number(e.target.value))}
            className="h-8 px-2 border border-line-strong rounded-md bg-bg text-[13px] text-fg tabular-nums outline-none cursor-pointer"
          >
            {options.map((h) => <option key={h} value={h}>{fmtHour(h)}</option>)}
          </select>
        </label>
      )}
      <div className="flex gap-2 mt-3.5">
        <Button variant="primary" disabled={busy} onClick={onAccept} className="h-[34px] px-4 text-[13px]">
          수락
        </Button>
        <Button variant="ghost" onClick={onToggleEdit} className="h-[34px] px-3 text-[13px]">
          {editing ? "시간 정하기 완료" : "시간 바꾸기"}
        </Button>
        <Button variant="text" onClick={onHide} className="h-[34px] px-2.5 text-[13px]">
          숨기기
        </Button>
      </div>
    </div>
  );
}
