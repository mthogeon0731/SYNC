"use client";
// 넛지 목록·기록·읽음 처리와 넛지 탭(새 넛지·기록)을 헤더(알림 숫자)와 Home이 함께 쓰도록 한 번만 폴링해 나눠 주는 Context

import { createContext, useContext, useState, ReactNode } from "react";
import { useNudges } from "@/hooks/useNudges";

export type NudgeTab = "new" | "history";

type NudgeCenter = ReturnType<typeof useNudges> & {
  tab: NudgeTab;
  setTab: (tab: NudgeTab) => void;
};

const NudgeContext = createContext<NudgeCenter | undefined>(undefined);

export function NudgeProvider({ children }: { children: ReactNode }) {
  const center = useNudges();
  // 헤더 '알림'이 Home의 넛지 탭을 '새 넛지'로 돌려놓을 수 있도록 탭 상태를 여기 둔다
  const [tab, setTab] = useState<NudgeTab>("new");
  return <NudgeContext.Provider value={{ ...center, tab, setTab }}>{children}</NudgeContext.Provider>;
}

export function useNudgeCenter() {
  const ctx = useContext(NudgeContext);
  if (!ctx) throw new Error("useNudgeCenter must be used within NudgeProvider");
  return ctx;
}
