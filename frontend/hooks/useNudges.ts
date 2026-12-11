"use client";

import { useCallback, useEffect, useState } from "react";
import { authFetch, API_BASE } from "@/lib/authFetch";

export interface Nudge {
  id: string;
  type: string;
  content: string;
  schedule_id: string | null;
  created_at: string;
  // 관련 일정 — 넛지 API가 함께 주면 그 값을, 없으면 화면이 그날 일정 목록에서 찾는다
  schedule?: { title: string; date: string; hour: number } | null;
}

export function useNudges() {
  const [nudges, setNudges]   = useState<Nudge[]>([]);
  const [history, setHistory] = useState<Nudge[]>([]);
  const [loading, setLoading] = useState(true);

  const fetchNudges = useCallback(async () => {
    try {
      const res = await authFetch(`${API_BASE}/api/nudges`);
      if (!res.ok) return;
      const data: Nudge[] = await res.json();
      setNudges(data);
    } catch {
      // 조용히 실패 — 넛지는 부가 기능
    } finally {
      setLoading(false);
    }
  }, []);

  // 읽은 넛지 최근 기록 — 실패하면 지금 목록을 그대로 둔다
  const fetchHistory = useCallback(async () => {
    try {
      const res = await authFetch(`${API_BASE}/api/nudges/history`);
      if (res.ok) setHistory(await res.json());
    } catch {
      // 조용히 실패 — 기록은 부가 기능
    }
  }, []);

  const markRead = useCallback(async (nudge: Nudge) => {
    setNudges((prev) => prev.filter((n) => n.id !== nudge.id));
    // 방금 확인한 넛지를 기록 맨 위에 — 서버 재조회를 기다리지 않는다
    setHistory((prev) => [nudge, ...prev.filter((n) => n.id !== nudge.id)]);
    try {
      const res = await authFetch(`${API_BASE}/api/nudges/${nudge.id}/read`, {
        method: "PATCH",
      });
      if (res.ok) return;
      console.warn("넛지 읽음 처리 실패:", res.status);
    } catch (e) {
      console.warn("넛지 읽음 처리 통신 에러:", e);
    }
    // 실패 시 재조회로 카드 복원 — 서버엔 미읽음인데 화면에서만 사라졌다가 다음 폴링에 다시 나타나는 불일치 방지
    await Promise.all([fetchNudges(), fetchHistory()]);
  }, [fetchNudges, fetchHistory]);

  useEffect(() => {
    const refresh = () => {
      fetchNudges();
      fetchHistory();
    };
    refresh();
    // 5분마다 폴링 (스케줄러 인터벌과 동기화) — 보이지 않는 탭은 건너뛴다(열어 둔 채 잊은 탭이 하루 내내 요청을 보내지 않게).
    // 탭으로 돌아오면 아래 focus 재조회가 바로 채운다
    const id = setInterval(() => {
      if (!document.hidden) fetchNudges();
    }, 5 * 60 * 1000);
    // Push 알림을 눌러 탭으로 돌아오면 다음 폴링까지 기다리지 않고 바로 재조회
    window.addEventListener("focus", refresh);
    return () => {
      clearInterval(id);
      window.removeEventListener("focus", refresh);
    };
  }, [fetchNudges, fetchHistory]);

  return { nudges, history, loading, markRead };
}
