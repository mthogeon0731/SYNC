"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useDate, todayString } from "@/contexts/DateContext";
import { useSchedule } from "@/hooks/useSchedule";
import { useSchedulePick } from "@/hooks/useSchedulePick";
import { useSuggestions } from "@/hooks/useSuggestions";
import { useTravelBetween } from "@/hooks/useTravelBetween";
import { useNowHour } from "@/hooks/useNowHour";
import ScheduleModal from "@/components/ScheduleModal";
import DateRow from "@/components/DateRow";
import FocusPanel from "@/components/FocusPanel";
import QuickAdd from "@/components/calendar/QuickAdd";
import DayTimeline from "@/components/calendar/DayTimeline";
import GhostCard from "@/components/calendar/GhostCard";
import type { Schedule, ScheduleSuggestion } from "@/types/schedule";
import { departInfo, isRated, untilLabel } from "@/lib/schedule";

const H = 64; // 타임라인 1시간 높이(px) — DayTimeline과 같은 값

export default function CalendarPage() {
  const { selectedDate } = useDate();
  const {
    schedules, loadedDate, selectedSchedule: modalSchedule, setSelectedSchedule: openModal,
    task, setTask, addSchedule, deleteSchedule, updateSchedule, fetchSchedules,
  } = useSchedule(selectedDate);
  const { visibleSuggestions, acceptSuggestion, dismissSuggestion } = useSuggestions(selectedDate, fetchSchedules);
  const nowHour = useNowHour();
  const today = todayString();
  const isToday = selectedDate === today;
  // 끝남 판정 기준 — 오늘은 지금 시각, 지난 날은 모두 끝남(∞), 미래 날은 모두 예정(-∞)
  const endedBefore = isToday ? nowHour : selectedDate < today ? Infinity : -Infinity;

  const sorted = useMemo(() => [...schedules].sort((a, b) => a.hour - b.hour), [schedules]);
  const travel = useTravelBetween(sorted);
  const pick = useSchedulePick(selectedDate);

  // 고스트 — 시간 바꾸기로 고른 시작, 시간 바꾸기가 열린 카드, 수락 요청 중인 카드
  const [ghostStart, setGhostStart] = useState<Record<string, number>>({});
  const [editingGhost, setEditingGhost] = useState<string | null>(null);
  const [acceptingId, setAcceptingId] = useState<string | null>(null);
  // 수락한 제안이 실제 일정으로 다시 조회되면 그 일정을 고른다 — 생성 API가 id를 돌려주지 않아 같은 날짜·제목·시각으로 찾는다
  const [pendingPick, setPendingPick] = useState<{ title: string; hour: number; date: string } | null>(null);
  if (pendingPick) {
    const made = pendingPick.date === selectedDate
      ? sorted.find((s) => s.title === pendingPick.title && Math.abs(s.hour - pendingPick.hour) < 1e-6)
      : undefined;
    if (made || pendingPick.date !== selectedDate) {
      setPendingPick(null);
      if (made) pick.select(String(made.id));
    }
  }

  const ghosts = visibleSuggestions.map((g) => ({
    id: g.original_id,
    start: ghostStart[g.original_id] ?? g.suggested_hour,
    duration: g.duration,
    title: g.title,
    reason: g.reason,
  }));

  const accept = async (g: ScheduleSuggestion) => {
    const hour = ghostStart[g.original_id] ?? g.suggested_hour;
    setAcceptingId(g.original_id);
    const ok = await acceptSuggestion(g, hour);
    setAcceptingId(null);
    if (ok) {
      setEditingGhost(null);
      setPendingPick({ title: g.title, hour, date: selectedDate });
    }
  };
  // 고스트 블록을 누르면 선택을 풀고 오른쪽 고스트 카드로 시선을 보낸다
  const focusGhost = (id: string) => {
    pick.clear();
    document.getElementById(`ghost-card-${id}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };

  // 날짜를 바꾸면 자동 스크롤 — 오늘은 지금 2시간 전, 다른 날은 첫 일정 1시간 전(없으면 08:00). 그날 일정이 도착한 뒤에 정한다
  const scrollRef = useRef<HTMLDivElement>(null);
  const scrolledFor = useRef<string | null>(null);
  useEffect(() => {
    const el = scrollRef.current;
    if (!el || scrolledFor.current === selectedDate) return;
    let hour: number;
    if (isToday) hour = nowHour - 2;
    else if (loadedDate === selectedDate) hour = sorted.length ? sorted[0].hour - 1 : 8;
    else return;
    scrolledFor.current = selectedDate;
    el.scrollTo({ top: Math.max(0, hour * H), behavior: "smooth" });
  }, [selectedDate, isToday, nowHour, loadedDate, sorted]);

  const isEnded = (s: Schedule) => s.hour + s.duration <= endedBefore;
  const next = sorted.find((s) => s.hour > endedBefore) ?? null;
  const focus = sorted.find((s) => String(s.id) === (pick.rateId ?? pick.selId)) ?? next;
  const prev = focus ? sorted[sorted.indexOf(focus) - 1] : undefined;
  const ratedCount = sorted.filter(isRated).length;
  const summary = sorted.length === 0 ? "" : `${sorted.length}건 · 별점 남긴 일정 ${ratedCount}건`;

  const saveRating = (rating: number, note: string) => {
    if (!focus) return;
    pick.clear();
    updateSchedule(focus.id, { rating, ...(note ? { ratingNote: note } : {}) });
  };

  return (
    <div className="h-full flex flex-col overflow-hidden">
      <DateRow summary={summary} />
      <QuickAdd text={task} onText={setTask} onAdd={addSchedule} />
      <div className="flex-1 min-h-0 mt-4 grid grid-cols-[minmax(0,1fr)_400px] grid-rows-1 border-t border-line">
        <div ref={scrollRef} className="min-h-0 overflow-y-auto border-r border-line">
          {sorted.length === 0 && (
            <p className="px-8 pt-4 text-[14px] text-fg-4">이 날짜에 등록된 일정이 없습니다. 위 입력줄에서 추가할 수 있습니다.</p>
          )}
          <DayTimeline
            schedules={sorted}
            ghosts={ghosts}
            endedBefore={endedBefore}
            nowHour={isToday ? nowHour : null}
            nextId={isToday && next ? String(next.id) : null}
            activeId={pick.rateId ?? pick.selId}
            ratingId={pick.rateId}
            onClick={(s) => pick.click(String(s.id), isEnded(s))}
            onOpen={openModal}
            onGhost={focusGhost}
          />
        </div>
        <aside className="min-h-0 overflow-y-auto px-7 py-6">
          <FocusPanel
            variant="calendar"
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
          {visibleSuggestions.map((g) => (
            <GhostCard
              key={g.original_id}
              suggestion={g}
              start={ghostStart[g.original_id] ?? g.suggested_hour}
              editing={editingGhost === g.original_id}
              busy={acceptingId === g.original_id}
              onStart={(hour) => setGhostStart((m) => ({ ...m, [g.original_id]: hour }))}
              onToggleEdit={() => setEditingGhost((id) => (id === g.original_id ? null : g.original_id))}
              onAccept={() => accept(g)}
              onHide={() => dismissSuggestion(g.original_id)}
            />
          ))}
        </aside>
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
