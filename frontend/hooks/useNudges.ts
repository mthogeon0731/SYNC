"use client";

import { useCallback, useEffect, useState } from "react";
import { authFetch } from "@/lib/authFetch";

export interface Nudge {
  id: string;
  type: string;
  content: string;
  schedule_id: string | null;
  created_at: string;
}

export function useNudges() {
  const [nudges, setNudges]   = useState<Nudge[]>([]);
  const [loading, setLoading] = useState(true);

  const fetchNudges = useCallback(async () => {
    try {
      const res = await authFetch("http://localhost:8000/api/nudges");
      if (!res.ok) return;
      const data: Nudge[] = await res.json();
      setNudges(data);
    } catch {
      // 조용히 실패 — 넛지는 부가 기능
    } finally {
      setLoading(false);
    }
  }, []);

  const markRead = useCallback(async (nudgeId: string) => {
    setNudges((prev) => prev.filter((n) => n.id !== nudgeId));
    try {
      await authFetch(`http://localhost:8000/api/nudges/${nudgeId}/read`, {
        method: "PATCH",
      });
    } catch {
      // 낙관적 업데이트 후 실패해도 UX 영향 없음
    }
  }, []);

  useEffect(() => {
    fetchNudges();
    // 5분마다 폴링 (스케줄러 인터벌과 동기화)
    const id = setInterval(fetchNudges, 5 * 60 * 1000);
    return () => clearInterval(id);
  }, [fetchNudges]);

  return { nudges, loading, markRead };
}
