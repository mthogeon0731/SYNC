"use client";
// 지금 시각(시 단위 소수, 13:31 → 13.516…)을 30초마다 갱신 — 지금 선·'29분 뒤'·끝난 일정 판정에 쓴다

import { useEffect, useState } from "react";

const hourNow = () => {
  const d = new Date();
  return d.getHours() + d.getMinutes() / 60;
};

export function useNowHour(): number {
  const [hour, setHour] = useState(hourNow);
  useEffect(() => {
    const id = setInterval(() => setHour(hourNow()), 30_000);
    return () => clearInterval(id);
  }, []);
  return hour;
}
