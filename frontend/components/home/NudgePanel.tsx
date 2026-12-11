"use client";
// Home 열 3 — 새 넛지(페이저·확인·관련 일정 보기)와 기록(읽은 넛지를 눌러 본문 펼치기)

import { useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import type { Schedule } from "@/types/schedule";
import type { Nudge } from "@/hooks/useNudges";
import { useNudgeCenter } from "@/contexts/NudgeContext";
import { todayString } from "@/contexts/DateContext";
import Button from "@/components/ui/Button";
import Segmented from "@/components/ui/Segmented";
import { parseNudge } from "@/lib/nudge";
import { fmtHour, plainText } from "@/lib/schedule";

const pad = (n: number) => String(n).padStart(2, "0");
const localDate = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const localTime = (d: Date) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;

/** 기록 줄의 시각 — 오늘이면 "오늘 08:45", 아니면 "11월 6일 16:20" */
function whenLabel(iso: string): string {
  const d = new Date(iso);
  const day = localDate(d) === todayString() ? "오늘" : `${d.getMonth() + 1}월 ${d.getDate()}일`;
  return `${day} ${localTime(d)}`;
}

interface Props {
  schedules: Schedule[];   // 선택한 날짜의 일정 — 관련 일정 시각·회복 휴식 블록을 찾는다
  selectedDate: string;
  onShow: (id: string, date: string) => void;
}

export default function NudgePanel({ schedules, selectedDate, onShow }: Props) {
  const { nudges, history, markRead, tab, setTab } = useNudgeCenter();
  const [page, setPage] = useState(0);
  const [openId, setOpenId] = useState<string | null>(null);

  const index = Math.min(page, Math.max(0, nudges.length - 1));
  const cur = nudges[index];
  const view = cur ? parseNudge(cur.type, cur.content) : null;

  // '14:00 일정 보기' 대상 — 회복은 그날 막아 둔 휴식 블록, 미팅 준비는 그 미팅
  const target = (n: Nudge) => {
    const date = n.schedule?.date ?? localDate(new Date(n.created_at));
    const sameDay = date === selectedDate;
    const v = parseNudge(n.type, n.content);
    if (v.restStart != null && sameDay) {
      const rest = schedules.find((s) => s.title === "회복 휴식" && Math.abs(s.hour - v.restStart!) < 1 / 120);
      if (rest) return { id: String(rest.id), date, label: `${fmtHour(rest.hour)} 휴식 보기` };
    }
    if (!n.schedule_id) return null;
    const hour = n.schedule?.hour ?? (sameDay ? schedules.find((s) => String(s.id) === n.schedule_id)?.hour : undefined);
    return { id: n.schedule_id, date, label: hour != null ? `${fmtHour(hour)} 일정 보기` : "일정 보기" };
  };
  const link = cur ? target(cur) : null;

  // 기록 줄 제목 — 회복은 "연속 일정 4건 뒤 15분 휴식"(관련 일정이 사슬의 마지막 미팅이라 제목으로 쓰면 오해),
  // 미팅 준비는 관련 일정 "09:00 제목", 둘 다 없으면 본문 첫 줄
  const headOf = (n: Nudge) => {
    const v = parseNudge(n.type, n.content);
    if (v.head) return v.head;
    if (n.schedule) return `${fmtHour(n.schedule.hour)} ${n.schedule.title}`;
    return plainText(v.action.split("\n")[0]);
  };

  return (
    <section className="min-h-0 flex flex-col">
      <div className="flex items-center justify-between px-7 pt-5">
        <Segmented
          ariaLabel="넛지 보기"
          options={[
            { value: "new", label: `새 넛지 ${nudges.length}` },
            { value: "history", label: "기록" },
          ]}
          value={tab}
          onChange={setTab}
          cellWidth={104}
          cellHeight={32}
        />
        {tab === "new" && nudges.length > 1 && (
          <div className="flex items-center text-[13px] text-fg-3">
            <button type="button" aria-label="이전 넛지" onClick={() => setPage(Math.max(0, index - 1))} className="w-[26px] h-[26px] flex items-center justify-center hover:text-fg">
              <ChevronLeft size={16} />
            </button>
            <span className="min-w-[34px] text-center tabular-nums">{index + 1} / {nudges.length}</span>
            <button type="button" aria-label="다음 넛지" onClick={() => setPage(Math.min(nudges.length - 1, index + 1))} className="w-[26px] h-[26px] flex items-center justify-center hover:text-fg">
              <ChevronRight size={16} />
            </button>
          </div>
        )}
      </div>

      {tab === "new" && cur && view && (
        <div className="flex-1 min-h-0 flex flex-col">
          <div className="flex-1 min-h-0 overflow-y-auto px-7 py-5">
            <div className="text-[13px] text-fg-3 tabular-nums">{view.kind} · {localTime(new Date(cur.created_at))}</div>
            {view.action && (
              <p className="mt-2 text-[16px] leading-[1.6] text-fg text-pretty whitespace-pre-line">{plainText(view.action)}</p>
            )}
            {view.rows.length > 0 && (
              <div className="mt-4 flex flex-col gap-3">
                {view.rows.map((r) => (
                  <div key={r.label} className="grid grid-cols-[72px_minmax(0,1fr)] gap-3">
                    <span className="text-[13px] leading-[1.65] text-fg-4">{r.label}</span>
                    <span className="text-[14px] leading-[1.65] text-fg-2 text-pretty">{plainText(r.value)}</span>
                  </div>
                ))}
              </div>
            )}
            {view.rest.map((line) => (
              <p key={line} className="mt-3 text-[14px] leading-[1.65] text-fg-3">{plainText(line)}</p>
            ))}
          </div>
          <div className="flex gap-2 px-7 pt-3.5 pb-[18px]">
            <Button
              variant="primary"
              onClick={() => { markRead(cur); setPage(0); }}
              className="flex-1 h-[38px]"
            >
              확인
            </Button>
            {link && (
              <Button variant="ghost" onClick={() => onShow(link.id, link.date)} className="h-[38px] px-3.5 tabular-nums">
                {link.label}
              </Button>
            )}
          </div>
        </div>
      )}

      {tab === "new" && !cur && (
        <p className="px-7 py-6 text-[14px] leading-[1.7] text-fg-3">
          새 넛지가 없습니다.
          <br />
          지난 넛지는 기록에서 다시 볼 수 있습니다.
        </p>
      )}

      {tab === "history" && (
        <div className="flex-1 min-h-0 overflow-y-auto px-7 py-2">
          {history.length === 0 && <p className="py-4 text-[14px] leading-[1.7] text-fg-3">확인한 넛지가 아직 없습니다.</p>}
          {history.map((n) => {
            const open = openId === n.id;
            return (
              <button
                key={n.id}
                type="button"
                aria-expanded={open}
                onClick={() => setOpenId(open ? null : n.id)}
                className="block w-full text-left py-3.5 border-b border-line"
              >
                <span className="block text-[13px] text-fg-4 tabular-nums">
                  {whenLabel(n.created_at)} · {n.type === "recovery" ? "회복" : "미팅 준비"}
                </span>
                <span className="block mt-1 text-[14px] font-medium text-fg truncate">{headOf(n)}</span>
                {open && (
                  <span className="block mt-2 text-[14px] leading-[1.7] text-fg-2 whitespace-pre-line">
                    {n.content.split("\n").map(plainText).filter(Boolean).join("\n")}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
