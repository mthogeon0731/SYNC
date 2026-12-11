"use client";
// Happiness 탭 — 주(월~일) 단위 행복 리포트: 주 이동·주간 만족도·요일별 막대·행복 요인·리포트 4줄 표

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import Button from "@/components/ui/Button";
import { fetchWeekReport, useWeekReport, weekReportKey, type WeekReport } from "@/hooks/useWeekReport";
import { addDays, mondayOf, ymd } from "@/lib/date";
import { factorLabel, parseReport } from "@/lib/report";
import { satColor } from "@/lib/schedule";

// 백엔드 주 리포트의 최소 별점 건수(_MIN_RECORDS)와 같은 값
const MIN_RECORDS = 3;

const navBtn = "w-7 h-7 flex items-center justify-center rounded-md text-fg-3 enabled:hover:bg-hover disabled:opacity-40 transition-colors duration-150";

/** "11월 2일–8일" · 달이 바뀌면 "10월 26일–11월 1일" */
function weekLabel(start: string): string {
  const s = new Date(`${start}T00:00:00`);
  const e = new Date(`${addDays(start, 6)}T00:00:00`);
  const head = `${s.getMonth() + 1}월 ${s.getDate()}일`;
  return s.getMonth() === e.getMonth() ? `${head}–${e.getDate()}일` : `${head}–${e.getMonth() + 1}월 ${e.getDate()}일`;
}

/** 분석 시각 — 오늘이면 "오늘 13:26", 아니면 "11월 9일 13:26" */
function analyzedAt(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  return ymd(d) === ymd(new Date()) ? `오늘 ${hm}` : `${d.getMonth() + 1}월 ${d.getDate()}일 ${hm}`;
}

function Band({ report, start }: { report: WeekReport; start: string }) {
  const avg = report.avg_rating;
  return (
    <div className="mt-[22px] grid grid-cols-[minmax(0,4fr)_minmax(0,5fr)_minmax(0,4fr)] border-y border-line">
      <div className="px-8 py-6 border-r border-line">
        <h2 className="text-[15px] font-semibold">주간 만족도</h2>
        <div className="flex items-baseline gap-1.5 mt-4">
          <span className="text-[44px] font-semibold tracking-[-0.03em] leading-none tabular-nums">{Math.round((avg / 5) * 100)}</span>
          <span className="text-[15px] text-fg-4">/100</span>
          <span className="ml-auto text-[14px] text-fg-2 tabular-nums">평균 {avg.toFixed(1)}점</span>
        </div>
        <div className="h-1.5 rounded-[3px] bg-grid mt-4 overflow-hidden">
          <div className="h-full rounded-[3px]" style={{ width: `${(avg / 5) * 100}%`, background: satColor(avg) }} />
        </div>
        <p className="mt-2.5 text-[13px] text-fg-3 tabular-nums">
          별점 {report.record_count}건, {report.days_rated === 7 ? "7일 모두 기록이 있습니다." : `기록 있는 날 ${report.days_rated}일`}
        </p>
      </div>

      <div className="px-8 py-6 border-r border-line">
        <h2 className="text-[15px] font-semibold">요일별</h2>
        <div className="grid grid-cols-7 gap-2.5 h-[150px] mt-4 items-end border-b border-line-strong">
          {report.trend.map((t) => {
            // 기록 없는 요일은 막대 없이 '–' (Home 별점 막대와 같은 규칙)
            const has = (t.count ?? (t.score > 0 ? 1 : 0)) > 0;
            return (
              <div key={t.day} className="flex flex-col justify-end items-stretch h-full gap-1">
                <span className="text-[12px] font-semibold text-fg-2 text-center tabular-nums">{has ? t.score.toFixed(1) : "–"}</span>
                {has && <span className="block rounded-t-[3px]" style={{ height: (t.score / 5) * 120, background: satColor(t.score) }} />}
              </div>
            );
          })}
        </div>
        <div className="grid grid-cols-7 gap-2.5 mt-1.5">
          {report.trend.map((t, i) => (
            <span key={t.day} className="text-[12px] text-fg-4 text-center tabular-nums">
              {t.day} {new Date(`${addDays(start, i)}T00:00:00`).getDate()}
            </span>
          ))}
        </div>
      </div>

      <div className="px-8 py-6">
        <h2 className="text-[15px] font-semibold">행복 요인</h2>
        <div className="flex flex-col gap-3.5 mt-[18px]">
          {report.radar.map((f) => (
            <div key={f.subject} className="grid grid-cols-[44px_minmax(0,1fr)_28px] gap-3 items-center">
              <span className="text-[13px] text-fg-3">{factorLabel(f.subject)}</span>
              <span className="h-1.5 rounded-[3px] bg-grid overflow-hidden">
                <span className="block h-full rounded-[3px] bg-fg-3" style={{ width: `${Math.min(100, f.value)}%` }} />
              </span>
              {/* 별점은 0.5점 이상이라 0은 그 요인 기록이 없다는 뜻 — 요일 막대처럼 '–' */}
              <span className="text-[13px] text-fg-2 text-right tabular-nums">{f.value > 0 ? f.value : "–"}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export default function HappinessPage() {
  const queryClient = useQueryClient();
  const thisMonday = mondayOf(ymd(new Date()));
  // 기본은 바로 지난 주 — 이번 주는 일요일이 지나야 분석할 수 있다
  const [start, setStart] = useState(() => addDays(thisMonday, -7));
  const { data, isError, refetch } = useWeekReport(start);

  const analyze = useMutation({
    mutationFn: (week: string) => fetchWeekReport(week, "POST"),
    onSuccess: (fresh, week) => queryClient.setQueryData(weekReportKey(week), fresh),
  });
  // 분석은 그 주에 묶어 본다 — 다른 주로 옮겨도 그 주 버튼·흐림이 따라오지 않게
  const busy = analyze.isPending && analyze.variables === start;
  const failed = analyze.isError && analyze.variables === start;
  const report = data?.report ?? null;
  const at = analyzedAt(report?.created_at ?? null);

  return (
    <div className="h-full overflow-y-auto">
      <div className="flex items-center gap-2.5 px-8 pt-[22px]">
        <h1 className="text-[22px] font-semibold tracking-[-0.01em] tabular-nums">{weekLabel(start)}</h1>
        <div className="flex gap-0.5">
          <button type="button" aria-label="이전 주" onClick={() => setStart(addDays(start, -7))} className={navBtn}>
            <ChevronLeft size={16} />
          </button>
          <button type="button" aria-label="다음 주" disabled={start >= thisMonday} onClick={() => setStart(addDays(start, 7))} className={navBtn}>
            <ChevronRight size={16} />
          </button>
        </div>
        {(report || busy) && <span className="ml-auto text-[13px] text-fg-3 tabular-nums">{busy ? "분석 중…" : `${at} 분석`}</span>}
        {report && (
          <Button variant="ghost" disabled={busy} onClick={() => analyze.mutate(start)} className="h-[34px] px-3.5 text-[13px]">
            {busy ? "분석 중…" : "다시 분석"}
          </Button>
        )}
      </div>
      {failed && <p role="alert" className="px-8 mt-2 text-[14px] text-danger">리포트를 만들지 못했습니다. 다시 분석을 눌러 주세요.</p>}

      {isError && !data ? (
        <div className="mx-8 mt-[22px] py-12 border-t border-line">
          <p className="text-[15px] leading-[1.7] text-fg-3">리포트를 불러오지 못했습니다.</p>
          <Button variant="ghost" onClick={() => refetch()} className="mt-4 h-9 px-3.5">
            다시 불러오기
          </Button>
        </div>
      ) : !data ? null : report ? (
        <div className={`transition-opacity duration-200 ${busy ? "opacity-50" : ""}`}>
          <Band report={report} start={start} />
          <div className="grid grid-cols-[minmax(0,4fr)_minmax(0,9fr)] gap-8 px-8 pt-7 pb-12">
            <div>
              <h2 className="text-[15px] font-semibold">주간 리포트</h2>
              <p className="mt-1.5 text-[13px] leading-[1.6] text-fg-4">{at} 분석. 같은 결과를 5분 동안 보여 줍니다.</p>
            </div>
            <div className="max-w-[760px]">
              {parseReport(report.content).map((r, i) => (
                <div key={i} className="grid grid-cols-[140px_minmax(0,1fr)] gap-5 py-4 border-b border-line">
                  <span className="text-[14px] leading-[1.75] text-fg-3">{r.label}</span>
                  <span className="text-[16px] leading-[1.75] text-fg-2 text-pretty">{r.text}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      ) : (
        <div className="mx-8 mt-[22px] py-12 border-t border-line text-[15px] leading-[1.7] text-fg-3">
          {data.in_progress ? (
            "이번 주는 일요일이 지나면 분석합니다. 그때까지 일정마다 별점을 남겨 주세요."
          ) : data.rated_count < MIN_RECORDS ? (
            "이 주에는 별점이 3건 미만이라 리포트를 만들지 않았습니다."
          ) : (
            <>
              아직 이 주 리포트가 없습니다.
              <div className="mt-4">
                <Button variant="primary" disabled={busy} onClick={() => analyze.mutate(start)} className="h-[38px] px-4">
                  {busy ? "분석 중…" : "이 주 분석하기"}
                </Button>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
