import { useState, useEffect, useCallback } from "react";
import { Schedule } from "@/types/schedule";
import { authFetch } from "@/lib/authFetch";

const formatTime = (f: number): string => {
  const totalM = Math.round(f * 60);
  let h = Math.floor(totalM / 60) % 24;
  if (h < 0) h += 24;
  const m = totalM % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
};

// DB snake_case → 프론트엔드 camelCase
const mapDbToSchedule = (item: any): Schedule => ({
  id: item.id,
  date: item.date,
  hour: item.hour,
  duration: item.duration,
  title: item.title,
  location: item.location ?? "",
  address: item.address ?? "",
  destLat: item.dest_lat ?? undefined,
  destLng: item.dest_lng ?? undefined,
  withWho: item.with_who,
  category: item.category ?? "",
  insight: item.insight,
  memo: item.memo ?? "",
  timeStr: item.time_str,
  rating: item.rating ?? undefined,
  ratingNote: item.rating_note ?? undefined,
  transitInfo: item.transit_info ?? undefined,
});

export function useSchedule(currentDate: string) {
  const [schedules, setSchedules] = useState<Schedule[]>([]);
  const [selectedSchedule, setSelectedSchedule] = useState<Schedule | null>(null);
  const [task, setTask] = useState("");

  const fetchSchedules = useCallback(async () => {
    if (!currentDate || currentDate.trim() === "") return;
    try {
      const res = await authFetch(`http://localhost:8000/api/schedules?date=${currentDate}`);
      if (!res.ok) throw new Error("일정 로드 실패");
      const data = await res.json();
      setSchedules(data.map(mapDbToSchedule));
    } catch (error) {
      console.error("❌ 페칭 에러:", error);
    }
  }, [currentDate]);

  useEffect(() => {
    fetchSchedules();
  }, [fetchSchedules]);

  const addSchedule = useCallback(async (hourFloat: number, duration: number) => {
    if (!task.trim()) return;

    const currentTask = task;
    setTask("");

    const endFloat = hourFloat + duration;
    const tempTimeStr = `${formatTime(hourFloat)} - ${formatTime(endFloat)}`;
    const tempId = `temp-${Date.now()}`;

    setSchedules((prev) => [
      ...prev,
      {
        id: tempId,
        date: currentDate,
        hour: hourFloat,
        duration: duration,
        title: currentTask,
        location: "분석 중...",
        address: "",
        withWho: "분석 중...",
        category: "",
        insight: "AI가 분석 중입니다... ✦",
        memo: "",
        timeStr: tempTimeStr,
        rating: 0,
      },
    ]);

    try {
      const res = await authFetch("http://localhost:8000/api/insight", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: currentTask,
          date: currentDate,
          hour: hourFloat,
          duration: duration,
        }),
      });

      if (res.ok) await fetchSchedules();
      else setSchedules((prev) => prev.filter((s) => s.id !== tempId));
    } catch {
      setSchedules((prev) => prev.filter((s) => s.id !== tempId));
    }
  }, [task, currentDate, fetchSchedules]);

  const deleteSchedule = useCallback(async (id: number | string) => {
    setSchedules((prev) => prev.filter((s) => s.id !== id));
    setSelectedSchedule(null);
    try {
      await authFetch(`http://localhost:8000/api/schedules/${id}`, { method: "DELETE" });
    } catch (e) {
      console.error("삭제 에러:", e);
    }
  }, []);

  const updateSchedule = useCallback(async (id: number | string, updated: Partial<Schedule>) => {
    setSchedules((prev) => prev.map((s) => s.id === id ? { ...s, ...updated } : s));
    try {
      const bodyData = {
        ...updated,
        date: updated.date || currentDate,
      };
      const res = await authFetch(`http://localhost:8000/api/schedules/${id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(bodyData),
      });
      if (!res.ok) {
        const errorData = await res.json();
        console.error("❌ 수정 실패:", res.status, errorData);
      }
    } catch (e) {
      console.error("수정 중 통신 에러:", e);
    }
  }, [currentDate]);

  return {
    schedules, selectedSchedule, setSelectedSchedule,
    task, setTask,
    addSchedule, deleteSchedule, updateSchedule, fetchSchedules,
  };
}
