"use client";

import { Search, Bell } from "lucide-react";
import DateSelector from "@/components/DateSelector";
import { useDate } from "@/contexts/DateContext";
import { useState, useEffect } from "react";

export default function Header() {
  const { selectedDate, setSelectedDate } = useDate();
  const [time, setTime] = useState("");

  useEffect(() => {
    const update = () => {
      const now = new Date();
      setTime(
        now.toLocaleTimeString("ko-KR", {
          hour: "2-digit",
          minute: "2-digit",
          hour12: false,
        })
      );
    };
    update();
    const id = setInterval(update, 15000);
    return () => clearInterval(id);
  }, []);

  if (!selectedDate) return <header className="h-16 bg-[#0D0F16]" />;

  return (
    <header className="h-16 flex items-center px-6 shrink-0 border-b border-white/[0.05] bg-[#0D0F16]/70 backdrop-blur-xl">
      {/* 날짜 선택기 */}
      <div className="shrink-0">
        <DateSelector
          selectedDate={selectedDate}
          onChange={setSelectedDate}
          isHeaderMode={true}
          darkMode={true}
        />
      </div>

      {/* 검색바 */}
      <div className="flex-1 flex justify-center px-8">
        <div className="flex items-center gap-2.5 bg-white/[0.04] border border-white/[0.06] rounded-xl px-4 py-2 w-full max-w-sm cursor-text hover:bg-white/[0.06] transition-colors">
          <Search size={13} className="text-[#5C6478] shrink-0" />
          <span className="text-[13px] text-[#5C6478] select-none">Ask SYNC anything...</span>
        </div>
      </div>

      {/* 시간 + 알림 */}
      <div className="flex items-center gap-3 shrink-0">
        <span className="font-mono font-bold text-[#9098A8] text-sm tabular-nums">{time}</span>
        <button className="relative w-8 h-8 flex items-center justify-center rounded-xl bg-white/[0.04] border border-white/[0.06] text-[#9098A8] hover:text-[#E0E0E0] hover:bg-white/[0.07] transition-colors">
          <Bell size={14} />
          <span className="absolute top-1.5 right-1.5 w-1.5 h-1.5 rounded-full bg-[#5EBFB5]" />
        </button>
      </div>
    </header>
  );
}
