"use client";

import { useDate } from "@/contexts/DateContext";
import { useSchedule } from "@/hooks/useSchedule";
import { useTravelBetween } from "@/hooks/useTravelBetween";
import { useNudges, Nudge } from "@/hooks/useNudges";
import { Sparkles, Brain, X } from "lucide-react";
import ScheduleModal from "@/components/ScheduleModal";
import { Schedule } from "@/types/schedule";
import React, { useMemo } from "react";

function hourToTime(hour: number): string {
  const h = Math.floor(hour);
  const m = Math.round((hour % 1) * 60);
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

const CATEGORY_COLORS: Record<string, string> = {
  업무:     "bg-blue-500/20   text-blue-300   border-blue-500/30",
  학업:     "bg-purple-500/20 text-purple-300 border-purple-500/30",
  식사:     "bg-amber-500/20  text-amber-300  border-amber-500/30",
  운동:     "bg-green-500/20  text-green-300  border-green-500/30",
  데이트:   "bg-pink-500/20   text-pink-300   border-pink-500/30",
  여가:     "bg-teal-500/20   text-teal-300   border-teal-500/30",
  카페:     "bg-orange-500/20 text-orange-300 border-orange-500/30",
  쇼핑:     "bg-rose-500/20   text-rose-300   border-rose-500/30",
  문화생활: "bg-indigo-500/20 text-indigo-300 border-indigo-500/30",
  휴식:     "bg-slate-500/20  text-slate-300  border-slate-500/30",
};

function AiNudgeCard({ nudge, onDismiss }: { nudge: Nudge; onDismiss: () => void }) {
  return (
    <div className="flex-1 flex flex-col overflow-hidden">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-1.5">
          <Sparkles size={11} className="text-[#5EBFB5]" />
          <span className="text-[9px] font-black text-[#5EBFB5] uppercase tracking-[0.15em]">
            AI Meeting Prep
          </span>
        </div>
        <button
          onClick={onDismiss}
          className="text-[#5C6478] hover:text-[#E0E0E0] transition-colors p-0.5 rounded"
        >
          <X size={12} />
        </button>
      </div>
      <div className="flex-1 overflow-y-auto bg-[#5EBFB5]/[0.04] border border-[#5EBFB5]/15 rounded-xl p-4">
        <p className="text-[12px] text-[#C8CDD8] leading-relaxed whitespace-pre-line">
          {nudge.content}
        </p>
      </div>
      <button
        onClick={onDismiss}
        className="mt-3 w-full py-2 rounded-xl bg-[#5EBFB5]/15 border border-[#5EBFB5]/30 text-[#5EBFB5] text-xs font-bold hover:bg-[#5EBFB5]/25 transition-colors"
      >
        확인 완료
      </button>
    </div>
  );
}

function NudgeCard({ schedule, label }: { schedule: Schedule; label: string }) {
  return (
    <div className="flex-1 flex flex-col justify-between overflow-hidden">
      <div className="space-y-2">
        <div className="text-[10px] text-[#9098A8] uppercase tracking-wider font-bold">{label}</div>
        <h3 className="text-[#E0E0E0] font-bold text-base leading-snug line-clamp-2">
          {schedule.title}
          {schedule.withWho ? `, ${schedule.withWho}과 미팅` : ""}
        </h3>
        {schedule.insight && (
          <div className="mt-2 bg-white/[0.04] rounded-xl p-3 border border-white/[0.05]">
            <div className="flex gap-2 items-start">
              <Sparkles size={11} className="text-[#5EBFB5] mt-0.5 shrink-0" />
              <p className="text-[11px] text-[#9098A8] leading-relaxed line-clamp-3">{schedule.insight}</p>
            </div>
          </div>
        )}
      </div>
      <div className="flex gap-2 mt-4">
        <button className="flex-1 py-2 rounded-xl bg-[#5EBFB5]/15 border border-[#5EBFB5]/30 text-[#5EBFB5] text-xs font-bold hover:bg-[#5EBFB5]/25 transition-colors">
          Accept
        </button>
        <button className="flex-1 py-2 rounded-xl bg-white/[0.05] border border-white/[0.07] text-[#9098A8] text-xs font-bold hover:bg-white/[0.08] transition-colors">
          Modify
        </button>
      </div>
    </div>
  );
}

export default function HomePage() {
  const { selectedDate } = useDate();
  const { schedules, selectedSchedule, setSelectedSchedule, deleteSchedule, updateSchedule } =
    useSchedule(selectedDate);
  const { nudges, markRead } = useNudges();

  const now = new Date();
  const currentHour = now.getHours() + now.getMinutes() / 60;

  const sorted = useMemo(() => [...schedules].sort((a, b) => a.hour - b.hour), [schedules]);
  const travelMap = useTravelBetween(sorted);
  const completedCount = sorted.filter((s) => s.hour + s.duration < currentHour).length;
  const currentTask = sorted.find((s) => currentHour >= s.hour && currentHour < s.hour + s.duration);
  const nextTask = sorted.find((s) => s.hour > currentHour);
  const nudgeTarget = nextTask ?? currentTask;

  const latestAiNudge = nudges[0] ?? null;

  const happinessScore = useMemo(() => {
    const rated = schedules.filter((s) => s.rating && s.rating > 0);
    if (rated.length === 0) return 0;
    const avg = rated.reduce((acc, s) => acc + (s.rating ?? 0), 0) / rated.length;
    return Math.round((avg / 5) * 100);
  }, [schedules]);

  const focusHours = useMemo(
    () => schedules
      .filter((s) => ["업무", "학업"].includes(s.category ?? ""))
      .reduce((acc, s) => acc + s.duration, 0),
    [schedules],
  );

  const ghostItems = useMemo(
    () => [...sorted].filter((s) => s.insight && s.insight.length > 0).slice(-3).reverse(),
    [sorted],
  );

  return (
    <div className="flex-1 p-5 h-full overflow-hidden">
      <div className="h-full grid grid-cols-12 grid-rows-[1fr_152px] gap-4">

        {/* ── Proactive Timeline ─────────────────────────────────────── */}
        <div className="col-span-7 row-span-1 rounded-2xl bg-[#1A1D28]/60 backdrop-blur-xl border border-white/[0.06] flex flex-col overflow-hidden">
          <div className="px-5 py-3.5 border-b border-white/[0.06] flex items-center justify-between shrink-0">
            <div>
              <p className="text-[9px] text-[#5EBFB5] font-bold uppercase tracking-[0.2em]">The Proactive</p>
              <h2 className="text-white font-bold text-sm leading-tight">Timeline</h2>
            </div>
            <div className="flex items-center gap-2 text-[10px] text-[#9098A8]">
              <span className="bg-white/[0.05] px-2 py-0.5 rounded-full">{sorted.length} Blocks</span>
              <span className="text-[#5EBFB5]">· {completedCount} Done ·</span>
              <span>Today</span>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto px-4 py-3 space-y-1">
            {sorted.length === 0 ? (
              <div className="h-full flex items-center justify-center text-[#5C6478] text-sm">
                이 날짜에 등록된 일정이 없습니다.
              </div>
            ) : (
              sorted.map((schedule, i) => {
                const isDone = schedule.hour + schedule.duration < currentHour;
                const isNow = currentHour >= schedule.hour && currentHour < schedule.hour + schedule.duration;
                const catColor = CATEGORY_COLORS[schedule.category ?? ""] ?? "bg-slate-500/20 text-slate-300 border-slate-500/30";
                const travel = travelMap[String(schedule.id)];
                const prevSched = i > 0 ? sorted[i - 1] : null;

                return (
                  <React.Fragment key={schedule.id}>
                    {travel && prevSched && (
                      <div className="flex gap-3 px-3 py-1.5">
                        <div className="w-11 shrink-0 text-right pt-1">
                          <span className="text-[10px] font-mono text-[#5EBFB5]/70">{hourToTime(travel.departAt)}</span>
                        </div>
                        <div className="flex flex-col items-center shrink-0">
                          <div className="w-px flex-1 border-l border-dashed border-[#5EBFB5]/20" />
                        </div>
                        <div className="flex-1 min-w-0 py-1">
                          <div className="flex items-start gap-2 p-2.5 rounded-xl border border-dashed border-[#5EBFB5]/20 bg-[#5EBFB5]/[0.04]">
                            <span className="text-sm shrink-0 mt-0.5">{travel.icon}</span>
                            <div className="flex-1 min-w-0">
                              <div className="flex items-center gap-1.5 mb-0.5 flex-wrap">
                                <span className="text-[11px] font-bold text-[#E0E0E0]">이동 · {travel.label} {travel.minutes}분</span>
                                <span className="text-[8px] font-black text-[#5EBFB5] bg-[#5EBFB5]/12 px-1.5 py-0.5 rounded uppercase tracking-wide">AI · TRAVEL</span>
                              </div>
                              {prevSched.location && schedule.location && (
                                <p className="text-[10px] text-[#5C6478] truncate">{prevSched.location} → {schedule.location}</p>
                              )}
                            </div>
                          </div>
                        </div>
                      </div>
                    )}
                    <div
                      onClick={() => setSelectedSchedule(schedule)}
                      className={`flex gap-3 p-3 rounded-xl cursor-pointer transition-all hover:bg-white/[0.04] ${isNow ? "bg-[#5EBFB5]/[0.07] border border-[#5EBFB5]/25" : "border border-transparent"} ${isDone ? "opacity-40" : ""}`}
                    >
                      <div className="w-11 shrink-0 text-right pt-0.5">
                        <span className="text-[10px] font-mono text-[#9098A8]">{hourToTime(schedule.hour)}</span>
                      </div>
                      <div className="flex flex-col items-center gap-0.5 shrink-0">
                        <div className={`w-2 h-2 rounded-full mt-1.5 shrink-0 ${isNow ? "bg-[#5EBFB5] shadow-[0_0_6px_rgba(94,191,181,0.6)]" : isDone ? "bg-[#3A3F52]" : "bg-[#5C6478]"}`} />
                        {i < sorted.length - 1 && <div className="w-px flex-1 bg-white/[0.05] min-h-[20px]" />}
                      </div>
                      <div className="flex-1 min-w-0 pb-1">
                        <div className="flex items-center gap-2 mb-1">
                          <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded border ${catColor}`}>{schedule.category ?? "일반"}</span>
                          {isNow && <span className="text-[9px] font-black text-[#5EBFB5] uppercase tracking-wider animate-pulse">NOW</span>}
                        </div>
                        <p className={`text-sm font-semibold leading-snug truncate ${isDone ? "text-[#3A3F52]" : isNow ? "text-white" : "text-[#E0E0E0]"}`}>
                          {schedule.title}
                        </p>
                        {schedule.location && (
                          <p className="text-[10px] text-[#5C6478] truncate mt-0.5">📍 {schedule.location}</p>
                        )}
                      </div>
                    </div>
                  </React.Fragment>
                );
              })
            )}
          </div>
        </div>

        {/* ── Killer Nudge Center ── */}
        <div className="col-span-5 row-span-1 rounded-2xl bg-[#1A1D28]/60 backdrop-blur-xl border border-[#5EBFB5]/20 shadow-[0_0_28px_rgba(94,191,181,0.06)] flex flex-col overflow-hidden relative">
          <div className="absolute top-4 right-4 flex items-center gap-1.5 z-10">
            <span className="text-[9px] text-[#5EBFB5]/60 font-bold">3 page</span>
            <div className="flex gap-1">
              {[0, 1, 2].map((i) => (
                <div key={i} className={`w-1.5 h-1.5 rounded-full ${i === 0 ? "bg-[#5EBFB5]" : "bg-[#5EBFB5]/20"}`} />
              ))}
            </div>
          </div>
          <div className="px-5 py-3.5 border-b border-white/[0.06] shrink-0">
            <p className="text-[9px] text-[#5EBFB5] font-bold uppercase tracking-[0.2em]">Killer Nudge</p>
            <h2 className="text-white font-bold text-sm leading-tight">Center</h2>
          </div>
          <div className="flex-1 p-5 flex flex-col overflow-hidden">
            {latestAiNudge ? (
              <AiNudgeCard nudge={latestAiNudge} onDismiss={() => markRead(latestAiNudge.id)} />
            ) : nudgeTarget ? (
              <NudgeCard schedule={nudgeTarget} label={nudgeTarget === currentTask ? "진행 중인 미팅" : "다가오는 미팅"} />
            ) : (
              <div className="h-full flex items-center justify-center text-[#5C6478] text-sm">오늘 넛지가 없습니다.</div>
            )}
          </div>
        </div>

        {/* ── Happiness Mini ── */}
        <div className="col-span-3 rounded-2xl bg-[#1A1D28]/60 backdrop-blur-xl border border-white/[0.06] p-5 flex flex-col justify-between overflow-hidden">
          <div className="text-[9px] text-[#9098A8] uppercase tracking-widest font-bold">Weekly Happiness</div>
          <div>
            <span className="text-5xl font-black text-[#E0E0E0] font-mono leading-none tabular-nums">{happinessScore}</span>
            <span className="text-[13px] text-[#5C6478] ml-1">/100</span>
          </div>
          <div className="text-[10px] text-[#5EBFB5]">
            {happinessScore >= 70 ? "Above weekly avg." : happinessScore > 0 ? "Tracking..." : "평가 데이터 없음"}
          </div>
        </div>

        {/* ── Focus Time Mini ── */}
        <div className="col-span-4 rounded-2xl bg-[#1A1D28]/60 backdrop-blur-xl border border-white/[0.06] p-5 flex flex-col justify-between overflow-hidden">
          <div className="text-[9px] text-[#9098A8] uppercase tracking-widest font-bold">Focus Time</div>
          <div className="flex items-end gap-1.5">
            <span className="text-5xl font-black text-[#E0E0E0] font-mono leading-none tabular-nums">{focusHours.toFixed(1)}</span>
            <span className="text-[13px] text-[#5C6478] pb-0.5">hrs</span>
          </div>
          <div className="w-full bg-white/[0.05] rounded-full h-1.5 overflow-hidden">
            <div className="h-full bg-[#5EBFB5] rounded-full transition-all duration-700" style={{ width: `${Math.min((focusHours / 8) * 100, 100)}%` }} />
          </div>
        </div>

        {/* ── Ghost Stream ── */}
        <div className="col-span-5 rounded-2xl bg-[#1A1D28]/60 backdrop-blur-xl border border-white/[0.06] flex flex-col overflow-hidden">
          <div className="px-5 py-3.5 border-b border-white/[0.06] flex items-center justify-between shrink-0">
            <div>
              <p className="text-[9px] text-[#9098A8] font-bold uppercase tracking-[0.15em]">Ghost</p>
              <h2 className="text-white font-bold text-sm leading-tight">Stream</h2>
            </div>
            <Brain size={13} className="text-[#5C6478]" />
          </div>
          <div className="flex-1 p-3 space-y-2 overflow-y-auto">
            {ghostItems.length === 0 ? (
              <div className="h-full flex items-center justify-center text-[#5C6478] text-xs text-center px-4">
                일정을 추가하면 LTM 인사이트가 표시됩니다.
              </div>
            ) : (
              ghostItems.map((s) => (
                <div key={s.id} className="p-3 rounded-xl bg-white/[0.03] border border-white/[0.05] hover:bg-white/[0.05] transition-colors cursor-default">
                  <div className="flex items-center gap-1.5 mb-1.5">
                    <span className="text-[8px] font-black text-[#5EBFB5]/70 uppercase tracking-wider bg-[#5EBFB5]/10 px-1.5 py-0.5 rounded">STRENGTHENING</span>
                    <span className="text-[9px] text-[#5C6478] truncate">{s.title}</span>
                  </div>
                  <p className="text-[11px] text-[#9098A8] leading-relaxed line-clamp-2">{s.insight}</p>
                </div>
              ))
            )}
          </div>
        </div>

      </div>

      {selectedSchedule && (
        <ScheduleModal
          schedule={selectedSchedule}
          onClose={() => setSelectedSchedule(null)}
          onDelete={deleteSchedule}
          onUpdate={updateSchedule}
        />
      )}
    </div>
  );
}
