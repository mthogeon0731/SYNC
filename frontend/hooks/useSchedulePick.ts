"use client";
// 고른 일정·별점 입력 중인 일정 (Home·Calendar 공용) — 날짜와 함께 두어 날짜를 바꾸면 따로 지우지 않아도 풀린다

import { useState } from "react";

type Picked = { id: string; date: string } | null;

export function useSchedulePick(date: string) {
  const [sel, setSel] = useState<Picked>(null);
  const [rate, setRate] = useState<Picked>(null);
  const selId = sel?.date === date ? sel.id : null;
  const rateId = rate?.date === date ? rate.id : null;

  return {
    selId,
    rateId,
    /** 한 번 누르기 — 끝난 일정이면 별점 입력이 열린다. 같은 블록을 다시 누르면 풀린다 */
    click(id: string, ended: boolean) {
      if (ended) {
        const on = rateId !== id;
        setSel(on ? { id, date } : null);
        setRate(on ? { id, date } : null);
      } else {
        setRate(null);
        setSel(selId === id ? null : { id, date });
      }
    },
    openRate(id: string) {
      setSel({ id, date });
      setRate({ id, date });
    },
    /** 다른 날짜의 일정도 고를 수 있다(넛지 '일정 보기') — 그 날짜로 바꾸면 선택이 살아난다 */
    select(id: string, on: string = date) {
      setRate(null);
      setSel({ id, date: on });
    },
    clear() {
      setSel(null);
      setRate(null);
    },
  };
}
