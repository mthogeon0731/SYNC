"use client";

import { useCallback, useRef, useEffect } from "react";
import QuickAlignment from "@/components/QuickAlignment";
import Timeline from "@/components/Timeline";
import ScheduleModal from "@/components/ScheduleModal";
import { useSchedule } from "@/hooks/useSchedule";
import { useSuggestions } from "@/hooks/useSuggestions";
import { useDate } from "@/contexts/DateContext";

const getLocalYYYYMMDD = (): string => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
};

export default function CalendarPage() {
  const { selectedDate } = useDate();
  const scrollRef = useRef<HTMLDivElement>(null);

  const { schedules, selectedSchedule, setSelectedSchedule, task, setTask, addSchedule, deleteSchedule, updateSchedule, fetchSchedules } =
    useSchedule(selectedDate);

  const { visibleSuggestions, acceptSuggestion, dismissSuggestion } =
    useSuggestions(selectedDate, fetchSchedules);

  const handleRate = useCallback(
    async (id: string, rating: number, note?: string) => {
      try { await updateSchedule(id, { rating, ...(note ? { ratingNote: note } : {}) }); }
      catch (e) { console.error("별점 저장 실패:", e); }
    },
    [updateSchedule],
  );

  useEffect(() => {
    if (!scrollRef.current) return;
    const isToday = selectedDate === getLocalYYYYMMDD();
    setTimeout(() => {
      if (!scrollRef.current) return;
      if (isToday) {
        const now = new Date();
        const targetHour = Math.max(0, now.getHours() + now.getMinutes() / 60 - 2);
        scrollRef.current.scrollTo({ top: targetHour * 112, behavior: "smooth" });
      } else {
        scrollRef.current.scrollTo({ top: 0, behavior: "smooth" });
      }
    }, 300);
  }, [selectedDate, schedules.length]);

  return (
    <div className="flex-1 flex flex-col h-full px-5 pb-5 pt-4 gap-4 overflow-hidden">
      <QuickAlignment task={task} setTask={setTask} onAdd={addSchedule} />
      <div ref={scrollRef} className="flex-1 min-h-0 overflow-y-auto rounded-2xl">
        <Timeline
          schedules={schedules}
          suggestions={visibleSuggestions}
          onSelect={setSelectedSchedule}
          onRate={handleRate}
          onSuggestionAccept={acceptSuggestion}
          onSuggestionDismiss={dismissSuggestion}
        />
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
