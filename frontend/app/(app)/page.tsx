"use client";

import { useMemo } from "react";
import { useDate, todayString } from "@/contexts/DateContext";
import { useSchedule } from "@/hooks/useSchedule";
import { useSchedulePick } from "@/hooks/useSchedulePick";
import { useTravelBetween } from "@/hooks/useTravelBetween";
import { useNowHour } from "@/hooks/useNowHour";
import { useWeekReport } from "@/hooks/useWeekReport";
import { addDays, mondayOf } from "@/lib/date";
import ScheduleModal from "@/components/ScheduleModal";
import DateRow from "@/components/DateRow";
import FocusPanel from "@/components/FocusPanel";
import DayRibbon from "@/components/home/DayRibbon";
import TodayScore from "@/components/home/TodayScore";
import NudgePanel from "@/components/home/NudgePanel";
import type { Schedule } from "@/types/schedule";
import { departInfo, isRated, untilLabel } from "@/lib/schedule";

export default function HomePage() {
  const { selectedDate, setSelectedDate } = useDate();
  const { schedules, selectedSchedule: modalSchedule, setSelectedSchedule: openModal, deleteSchedule, updateSchedule } =
    useSchedule(selectedDate);
  const nowHour = useNowHour();
  const today = todayString();
  const isToday = selectedDate === today;
  // 끝남 판정 기준 — 오늘은 지금 시각, 지난 날은 모두 끝남(∞), 미래 날은 모두 예정(-∞)
  const endedBefore = isToday ? nowHour : selectedDate < today ? Infinity : -Infinity;

  const sorted = useMemo(() => [...schedules].sort((a, b) => a.hour - b.hour), [schedules]);
  const travel = useTravelBetween(sorted);
  const pick = useSchedulePick(selectedDate);
  // 보고 있는 날의 지난주(그 주 바로 앞 월~일) 주간 리포트 평균 — 오늘이면 Happiness 탭 기본 주와 같은 캐시를 쓴다
  const lastWeek = useWeekReport(addDays(mondayOf(selectedDate), -7)).data?.report ?? null;
  const lastWeekScore = lastWeek ? Math.round((lastWeek.avg_rating / 5) * 100) : null;

  const isEnded = (s: Schedule) => s.hour + s.duration <= endedBefore;
  const ended = sorted.filter(isEnded);
  const pendingCount = ended.filter((s) => !isRated(s)).length;
  const next = sorted.find((s) => s.hour > endedBefore) ?? null;
  const focus = sorted.find((s) => String(s.id) === (pick.rateId ?? pick.selId)) ?? next;

  const summary =
    sorted.length === 0 ? ""
    : ended.length === 0 ? `${sorted.length}건`
    : pendingCount > 0 ? `${sorted.length}건 · 평가 안 한 일정 ${pendingCount}건`
    : `${sorted.length}건 · 끝난 일정 모두 평가함`;

  const saveRating = (rating: number, note: string) => {
    if (!focus) return;
    pick.clear();
    updateSchedule(focus.id, { rating, ...(note ? { ratingNote: note } : {}) });
  };
  // 넛지 '일정 보기' — 다른 날짜의 일정이면 그 날짜로 옮긴다
  const showSchedule = (id: string, date: string) => {
    setSelectedDate(date);
    pick.select(id, date);
  };

  const prev = focus ? sorted[sorted.indexOf(focus) - 1] : undefined;
  const nowToday = isToday ? nowHour : null;

  return (
    <div className="h-full flex flex-col overflow-hidden">
      <DateRow summary={summary} />
      <div className="flex-none px-8 pt-[18px]">
        <DayRibbon
          schedules={sorted}
          endedBefore={endedBefore}
          nowHour={nowToday}
          nextId={isToday && next ? String(next.id) : null}
          activeId={pick.rateId ?? pick.selId}
          ratingId={pick.rateId}
          travel={travel}
          onClick={(s) => pick.click(String(s.id), isEnded(s))}
          onOpen={openModal}
          onRate={(s) => pick.openRate(String(s.id))}
        />
      </div>
      <div className="flex-1 min-h-0 mt-4 grid grid-cols-[minmax(0,4fr)_minmax(0,5fr)_minmax(0,4fr)] grid-rows-1 border-t border-line">
        <TodayScore schedules={sorted} ended={ended} lastWeekScore={lastWeekScore} onRate={(s) => pick.openRate(String(s.id))} />
        <section className="min-h-0 overflow-y-auto px-8 py-6 border-r border-line">
          <FocusPanel
            variant="home"
            schedule={focus}
            selected={!!(pick.rateId ?? pick.selId)}
            rating={!!focus && String(focus.id) === pick.rateId}
            ended={!!focus && isEnded(focus)}
            until={isToday && focus && focus.hour > nowHour ? untilLabel(focus.hour, nowHour) : ""}
            travel={isToday ? departInfo(focus, prev, focus ? travel[String(focus.id)] : null, nowHour) : null}
            onClose={pick.clear}
            onRate={() => focus && pick.openRate(String(focus.id))}
            onSaveRating={saveRating}
            onCancelRating={pick.clear}
            onOpen={() => focus && openModal(focus)}
          />
        </section>
        <NudgePanel schedules={sorted} selectedDate={selectedDate} onShow={showSchedule} />
      </div>

      {modalSchedule && (
        <ScheduleModal
          schedule={modalSchedule}
          onClose={() => openModal(null)}
          onDelete={deleteSchedule}
          onUpdate={updateSchedule}
        />
      )}
    </div>
  );
}
