"use client";
// 날짜 줄 — 선택 날짜 버튼(월 달력 팝오버)·하루 이동·오늘로·탭별 요약. Home·Calendar·Reflection 맨 위에 둔다

import { useEffect, useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useDate, todayString } from "@/contexts/DateContext";
import Button from "@/components/ui/Button";
import { addDays } from "@/lib/date";

const WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"];
const pad = (n: number) => String(n).padStart(2, "0");
const ymd = (y: number, m: number, d: number) => `${y}-${pad(m)}-${pad(d)}`;

const navBtn = "w-7 h-7 flex items-center justify-center rounded-md text-fg-3 hover:bg-hover transition-colors duration-150";

export default function DateRow({ summary }: { summary?: ReactNode }) {
  const { selectedDate, setSelectedDate } = useDate();
  const today = todayString();
  const [open, setOpen] = useState(false);
  // 팝오버에 보이는 달 { y, m(1~12) } — 열 때마다 선택 날짜의 달로 맞춘다
  const [view, setView] = useState({ y: 0, m: 0 });

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const label = new Date(`${selectedDate}T00:00:00`).toLocaleDateString("ko-KR", {
    month: "long", day: "numeric", weekday: "long",
  });

  const toggle = () => {
    if (!open) {
      const [y, m] = selectedDate.split("-").map(Number);
      setView({ y, m });
    }
    setOpen((o) => !o);
  };
  const shiftMonth = (delta: number) =>
    setView(({ y, m }) => {
      const d = new Date(y, m - 1 + delta, 1);
      return { y: d.getFullYear(), m: d.getMonth() + 1 };
    });
  const pick = (date: string) => {
    setSelectedDate(date);
    setOpen(false);
  };

  // 월요일 시작 — 1일 앞의 빈칸 수는 (요일 + 6) % 7
  const lead = (new Date(view.y, view.m - 1, 1).getDay() + 6) % 7;
  const days = new Date(view.y, view.m, 0).getDate();

  return (
    <div className="relative z-20 flex-none flex items-center gap-2.5 px-8 pt-[22px]">
      <button
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={toggle}
        className="-ml-1.5 px-1.5 py-0.5 rounded-md text-[22px] font-semibold tracking-[-0.01em] tabular-nums hover:bg-hover transition-colors duration-150"
      >
        {label}
      </button>
      <div className="flex gap-0.5">
        <button type="button" aria-label="전날" onClick={() => setSelectedDate(addDays(selectedDate, -1))} className={navBtn}>
          <ChevronLeft size={16} />
        </button>
        <button type="button" aria-label="다음 날" onClick={() => setSelectedDate(addDays(selectedDate, 1))} className={navBtn}>
          <ChevronRight size={16} />
        </button>
      </div>
      {selectedDate !== today && (
        <Button variant="link" onClick={() => setSelectedDate(today)} className="text-[13px]">
          오늘로
        </Button>
      )}
      {summary && <span className="ml-auto text-[13px] text-fg-3 tabular-nums">{summary}</span>}

      {open && (
        <>
          {/* 바깥을 누르면 닫힌다 */}
          <div className="fixed inset-0 z-10" onClick={() => setOpen(false)} />
          <div
            role="dialog"
            aria-label="날짜 선택"
            className="absolute left-[26px] top-16 z-20 w-[292px] p-3.5 bg-raised border border-line-strong rounded-[10px] shadow-pop"
          >
            <div className="flex items-center justify-between mb-2.5">
              <button type="button" aria-label="이전 달" onClick={() => shiftMonth(-1)} className={navBtn}>
                <ChevronLeft size={16} />
              </button>
              <span className="text-[14px] font-semibold tabular-nums">{view.y}년 {view.m}월</span>
              <button type="button" aria-label="다음 달" onClick={() => shiftMonth(1)} className={navBtn}>
                <ChevronRight size={16} />
              </button>
            </div>
            <div className="grid grid-cols-7 gap-0.5 mb-1 text-[12px] text-fg-4 text-center">
              {WEEKDAYS.map((w) => <span key={w}>{w}</span>)}
            </div>
            <div className="grid grid-cols-7 gap-0.5">
              {Array.from({ length: lead }, (_, i) => <span key={`lead-${i}`} />)}
              {Array.from({ length: days }, (_, i) => {
                const date = ymd(view.y, view.m, i + 1);
                const selected = date === selectedDate;
                const isToday = date === today;
                return (
                  <button
                    key={date}
                    type="button"
                    aria-label={`${view.m}월 ${i + 1}일`}
                    aria-pressed={selected}
                    onClick={() => pick(date)}
                    className={`h-[34px] rounded-md text-[13px] tabular-nums transition-colors duration-150 ${
                      selected
                        ? "bg-accent text-on-accent font-semibold"
                        : isToday
                          ? "text-accent-ink font-semibold hover:bg-hover"
                          : "text-fg hover:bg-hover"
                    }`}
                  >
                    {i + 1}
                  </button>
                );
              })}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
