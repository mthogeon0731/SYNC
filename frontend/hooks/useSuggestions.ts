"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import { ScheduleSuggestion } from "@/types/schedule";
import { authFetch } from "@/lib/authFetch";

export function useSuggestions(selectedDate: string, onScheduleAdded: () => void) {
  const [suggestions, setSuggestions]   = useState<ScheduleSuggestion[]>([]);
  const [dismissedIds, setDismissedIds] = useState<Set<string>>(new Set());
  const [isLoading, setIsLoading]       = useState(false);

  useEffect(() => {
    if (!selectedDate) return;
    setSuggestions([]);
    setDismissedIds(new Set());
    setIsLoading(true);

    authFetch(`http://localhost:8000/api/schedules/suggestions?date=${selectedDate}`)
      .then((res) => (res.ok ? res.json() : []))
      .then((data) => setSuggestions(Array.isArray(data) ? data : []))
      .catch(() => setSuggestions([]))
      .finally(() => setIsLoading(false));
  }, [selectedDate]);

  const visibleSuggestions = useMemo(
    () => suggestions.filter((s) => !dismissedIds.has(s.original_id)),
    [suggestions, dismissedIds],
  );

  const acceptSuggestion = useCallback(
    async (suggestion: ScheduleSuggestion, hour: number) => {
      try {
        const res = await authFetch("http://localhost:8000/api/schedules", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title:    suggestion.title,
            category: suggestion.category,
            hour,
            duration: suggestion.duration,
            date:     selectedDate,
          }),
        });
        if (res.ok) {
          setDismissedIds((prev) => new Set([...prev, suggestion.original_id]));
          onScheduleAdded();
        }
      } catch (e) {
        console.error("Ghost Block 수락 실패:", e);
      }
    },
    [selectedDate, onScheduleAdded],
  );

  const dismissSuggestion = useCallback((originalId: string) => {
    setDismissedIds((prev) => new Set([...prev, originalId]));
  }, []);

  return { visibleSuggestions, isLoading, acceptSuggestion, dismissSuggestion };
}
