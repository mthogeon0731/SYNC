import { useState, useEffect, useCallback, useRef } from "react";
import { Schedule, ScheduleRow } from "@/types/schedule";
import { authFetch, API_BASE } from "@/lib/authFetch";

const formatTime = (f: number): string => {
  const totalM = Math.round(f * 60);
  let h = Math.floor(totalM / 60) % 24;
  if (h < 0) h += 24;
  const m = totalM % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
};

// DB snake_case → 프론트엔드 camelCase (NULL 문자열 컬럼은 ""로 맞춰 Schedule 타입과 일치)
const mapDbToSchedule = (item: ScheduleRow): Schedule => ({
  id: item.id,
  date: item.date,
  hour: item.hour,
  duration: item.duration,
  title: item.title,
  location: item.location ?? "",
  address: item.address ?? "",
  destLat: item.dest_lat ?? undefined,
  destLng: item.dest_lng ?? undefined,
  withWho: item.with_who ?? "",
  category: item.category ?? "",
  insight: item.insight ?? "",
  memo: item.memo ?? "",
  timeStr: item.time_str ?? "",
  rating: item.rating ?? undefined,
  ratingNote: item.rating_note ?? undefined,
  transitInfo: item.transit_info ?? undefined,
});

export function useSchedule(currentDate: string) {
  const [schedules, setSchedules] = useState<Schedule[]>([]);
  // schedules가 어느 날짜의 응답인지 — 날짜를 바꾼 직후 화면에 남은 이전 날짜 목록과 구분한다(Calendar 자동 스크롤)
  const [loadedDate, setLoadedDate] = useState<string | null>(null);
  const [selectedSchedule, setSelectedSchedule] = useState<Schedule | null>(null);
  const [task, setTask] = useState("");
  // 최신 선택일 — 날짜를 바꾼 뒤 늦게 도착한 이전 날짜 응답이 목록을 덮어쓰지 않게 거르는 기준
  const latestDate = useRef(currentDate);
  useEffect(() => { latestDate.current = currentDate; }, [currentDate]);

  const fetchSchedules = useCallback(async () => {
    if (!currentDate || currentDate.trim() === "") return;
    try {
      const res = await authFetch(`${API_BASE}/api/schedules?date=${currentDate}`);
      if (!res.ok) throw new Error("일정 로드 실패");
      const data = await res.json();
      if (latestDate.current !== currentDate) return;
      setSchedules(data.map(mapDbToSchedule));
      setLoadedDate(currentDate);
    } catch (error) {
      console.error("❌ 페칭 에러:", error);
    }
  }, [currentDate]);

  useEffect(() => {
    fetchSchedules();
  }, [fetchSchedules]);

  // 성공 여부를 반환 — 호출부(Calendar 빠른 추가 줄)가 실패 안내를 띄울 수 있도록.
  // 서버가 한도·과부하로 거절(429·503)했으면 "busy" — 문장을 고칠 일이 아니라 잠시 뒤 다시 보내면 되는 경우
  const addSchedule = useCallback(async (hourFloat: number, duration: number): Promise<boolean | "busy"> => {
    if (!task.trim()) return false;
    let busy = false;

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
      const res = await authFetch(`${API_BASE}/api/insight`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: currentTask,
          date: currentDate,
          hour: hourFloat,
          duration: duration,
        }),
      });

      if (res.ok) {
        await fetchSchedules();
        return true;
      }
      busy = res.status === 429 || res.status === 503;
      console.error("❌ 일정 추가 실패:", res.status);
    } catch (e) {
      console.error("일정 추가 중 통신 에러:", e);
    }
    // 실패 — 임시 블록을 지우고 입력 문장을 되살림(그 사이 새로 입력한 텍스트가 있으면 유지)
    setSchedules((prev) => prev.filter((s) => s.id !== tempId));
    setTask((t) => t || currentTask);
    return busy ? "busy" : false;
  }, [task, currentDate, fetchSchedules]);

  const deleteSchedule = useCallback(async (id: number | string) => {
    setSchedules((prev) => prev.filter((s) => s.id !== id));
    setSelectedSchedule(null);
    try {
      const res = await authFetch(`${API_BASE}/api/schedules/${id}`, { method: "DELETE" });
      if (res.ok) return;
      console.error("❌ 삭제 실패:", res.status);
    } catch (e) {
      console.error("삭제 에러:", e);
    }
    // 실패 시 재조회로 서버 상태 복원 — 화면에서만 지워지고 DB에는 남는 불일치 방지
    await fetchSchedules();
  }, [fetchSchedules]);

  const updateSchedule = useCallback(async (id: number | string, updated: Partial<Schedule>) => {
    setSchedules((prev) => prev.map((s) => s.id === id ? { ...s, ...updated } : s));
    try {
      // 바뀐 필드만 전송 — 선택일(date)을 끼워 넣으면 다른 날짜의 일정이 그 날짜로 옮겨짐
      const res = await authFetch(`${API_BASE}/api/schedules/${id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(updated),
      });
      if (res.ok) return true;
      const errorData = await res.json();
      console.error("❌ 수정 실패:", res.status, errorData);
    } catch (e) {
      console.error("수정 중 통신 에러:", e);
    }
    // 실패 시 재조회로 낙관적 반영을 되돌림 — 별점이 보이는데 DB는 NULL인 불일치 방지
    await fetchSchedules();
    return false;
  }, [fetchSchedules]);

  // AI 분석 중인 임시 블록(temp-*)은 서버에 없는 id라 열면 수정·삭제가 실패하므로 선택을 막음
  const selectSchedule = useCallback((s: Schedule | null) => {
    if (s && String(s.id).startsWith("temp-")) return;
    setSelectedSchedule(s);
  }, []);

  return {
    schedules, loadedDate, selectedSchedule, setSelectedSchedule: selectSchedule,
    task, setTask,
    addSchedule, deleteSchedule, updateSchedule, fetchSchedules,
  };
}
