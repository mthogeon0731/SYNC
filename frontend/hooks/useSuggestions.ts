"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import { ScheduleSuggestion } from "@/types/schedule";
import { authFetch, API_BASE } from "@/lib/authFetch";
import { todayString } from "@/contexts/DateContext";

export function useSuggestions(selectedDate: string, onScheduleAdded: () => void) {
  const [suggestions, setSuggestions]   = useState<ScheduleSuggestion[]>([]);
  const [dismissedIds, setDismissedIds] = useState<Set<string>>(new Set());
  const [isLoading, setIsLoading]       = useState(false);

  // '어제 미완료 → 오늘' 추천이라 오늘만 조회 — 다른 날짜는 아직 안 한 일정까지 미완료로 잡히고 LLM만 호출됨
  const shouldFetch = !!selectedDate && selectedDate === todayString();

  // 날짜가 바뀌면 이전 추천·숨김 목록 초기화 — effect 대신 렌더 중 조정(React 권장 패턴)
  const [resetFor, setResetFor] = useState<string | null>(null);
  if (selectedDate !== resetFor) {
    setResetFor(selectedDate);
    setSuggestions([]);
    setDismissedIds(new Set());
    setIsLoading(shouldFetch);
  }

  useEffect(() => {
    if (!shouldFetch) return;

    // 날짜를 바꾼 뒤 늦게 도착한 이전 날짜 추천은 버림
    let cancelled = false;
    authFetch(`${API_BASE}/api/schedules/suggestions?date=${selectedDate}`)
      .then((res) => (res.ok ? res.json() : []))
      .then((data) => { if (!cancelled) setSuggestions(Array.isArray(data) ? data : []); })
      .catch(() => { if (!cancelled) setSuggestions([]); })
      .finally(() => { if (!cancelled) setIsLoading(false); });
    return () => { cancelled = true; };
  }, [selectedDate, shouldFetch]);

  const visibleSuggestions = useMemo(
    () => suggestions.filter((s) => !dismissedIds.has(s.original_id)),
    [suggestions, dismissedIds],
  );

  // 성공 여부를 반환 — 호출부가 새로 생긴 일정을 고르거나 버튼을 다시 켤 수 있도록
  const acceptSuggestion = useCallback(
    async (suggestion: ScheduleSuggestion, hour: number): Promise<boolean> => {
      try {
        const res = await authFetch(`${API_BASE}/api/schedules`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title:    suggestion.title,
            category: suggestion.category,
            hour,
            duration: suggestion.duration,
            date:     selectedDate,
            // 원본(어제 일정)의 동행인·장소를 백엔드가 이어받도록 전달
            original_id: suggestion.original_id,
          }),
        });
        if (res.ok) {
          setDismissedIds((prev) => new Set([...prev, suggestion.original_id]));
          onScheduleAdded();
          return true;
        }
        console.error("Ghost Block 수락 실패:", res.status);
      } catch (e) {
        console.error("Ghost Block 수락 실패:", e);
      }
      return false;
    },
    [selectedDate, onScheduleAdded],
  );

  const dismissSuggestion = useCallback((originalId: string) => {
    setDismissedIds((prev) => new Set([...prev, originalId]));
  }, []);

  return { visibleSuggestions, isLoading, acceptSuggestion, dismissSuggestion };
}
