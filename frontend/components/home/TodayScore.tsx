"use client";
// Home 열 1 — 오늘 만족도(평균 별점 → 100점 점수·게이지), 평가 안 한 일정, 집중 시간

import type { Schedule } from "@/types/schedule";
import { fmtHour, isRated, satColor } from "@/lib/schedule";
import { compareLine } from "@/lib/report";

interface Props {
  schedules: Schedule[];
  ended: Schedule[];      // 종료 시각이 지난 일정
  lastWeekScore: number | null;  // 지난주 주간 리포트 평균(0–100) — 리포트가 없으면 null
  onRate: (s: Schedule) => void;
}

export default function TodayScore({ schedules, ended, lastWeekScore, onRate }: Props) {
  const rated = schedules.filter(isRated);
  const avg = rated.length ? rated.reduce((a, s) => a + s.rating!, 0) / rated.length : null;
  const score = avg != null ? Math.round((avg / 5) * 100) : null;
  const pending = ended.filter((s) => !isRated(s));
  const focus = schedules
    .filter((s) => s.category === "업무" || s.category === "학업")
    .reduce((a, s) => a + s.duration, 0);

  return (
    <section className="min-h-0 overflow-y-auto px-8 py-6 border-r border-line flex flex-col">
      <div className="flex items-baseline justify-between">
        <h2 className="text-[15px] font-semibold">오늘 만족도</h2>
        <span className="text-[13px] text-fg-4 tabular-nums">{rated.length ? `별점 ${rated.length}건 평균` : "평가 데이터 없음"}</span>
      </div>
      <div className="flex items-baseline gap-1.5 mt-4">
        <span className="text-[44px] font-semibold tracking-[-0.03em] leading-none tabular-nums">{score ?? "–"}</span>
        <span className="text-[15px] text-fg-4">/100</span>
        <span className="ml-auto text-[14px] text-fg-2 tabular-nums">평균 {avg != null ? `${avg.toFixed(1)}점` : "–"}</span>
      </div>
      <div className="h-1.5 rounded-[3px] bg-grid mt-4 overflow-hidden">
        <div
          className="h-full rounded-[3px] transition-[width] duration-400 ease-ui"
          style={{ width: `${avg != null ? (avg / 5) * 100 : 0}%`, background: satColor(avg) }}
        />
      </div>
      {score != null && lastWeekScore != null && (
        <p className="mt-2.5 text-[13px] text-fg-3 tabular-nums">{compareLine(score, lastWeekScore)}</p>
      )}

      {schedules.length > 0 && (
        <>
          <h3 className="mt-6 mb-2 text-[13px] font-medium text-fg-3 tabular-nums">평가 안 한 일정 {pending.length}</h3>
          {pending.length > 0 ? (
            <div className="flex flex-col gap-1.5">
              {pending.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => onRate(s)}
                  className="flex items-center justify-between gap-3 px-3 py-2.5 border border-line rounded-lg bg-raised text-left hover:border-accent-line transition-colors duration-160"
                >
                  <span className="min-w-0 truncate">
                    <span className="text-[13px] text-fg-4 tabular-nums">{fmtHour(s.hour)}</span>
                    <span className="ml-2 text-[14px] text-fg">{s.title}</span>
                  </span>
                  <span className="flex-none text-[13px] font-semibold text-accent-ink">평가하기</span>
                </button>
              ))}
            </div>
          ) : (
            <p className="text-[13px] leading-[1.6] text-fg-3">
              {ended.length > 0
                ? "끝난 일정을 모두 평가했습니다. 다음 넛지와 제안이 이 기록을 씁니다."
                : "아직 끝난 일정이 없습니다."}
            </p>
          )}
        </>
      )}

      <div className="mt-auto pt-4 border-t border-line">
        <div className="flex justify-between items-baseline">
          <span className="text-[13px] text-fg-3">집중 시간</span>
          <span>
            <span className="text-[18px] font-semibold tabular-nums">{focus.toFixed(1)}</span>
            <span className="text-[13px] text-fg-4"> / 8시간</span>
          </span>
        </div>
        <div className="h-[3px] bg-grid mt-2">
          <div className="h-full bg-accent" style={{ width: `${Math.min(100, (focus / 8) * 100)}%` }} />
        </div>
      </div>
    </section>
  );
}
