"use client";

import { useState, useEffect, useRef, useCallback } from "react";

/**
 * 🌟 [Interface] Props 규격 정의
 * isHeaderMode가 추가되어야 page.tsx의 에러가 사라집니다.
 */
interface Props {
  selectedDate: string; // YYYY-MM-DD
  onChange: (date: string) => void;
  isHeaderMode?: boolean;
  darkMode?: boolean;
}

type FieldType = "year" | "month" | "day" | null;

export default function DateSelector({
  selectedDate,
  onChange,
  isHeaderMode = false,
  darkMode = false,
}: Props) {
  const [isOpen, setIsOpen] = useState(false);
  const [activeField, setActiveField] = useState<FieldType>(null);

  const [year, setYear] = useState("");
  const [month, setMonth] = useState("");
  const [day, setDay] = useState("");

  const yearRef = useRef<HTMLInputElement>(null);
  const monthRef = useRef<HTMLInputElement>(null);
  const dayRef = useRef<HTMLInputElement>(null);

  // 부모의 날짜 상태와 내부 입력 칸 동기화
  useEffect(() => {
    if (!selectedDate) return;
    const [y, m, d] = selectedDate.split("-");
    setYear(y || "");
    setMonth(m || "");
    setDay(d || "");
  }, [selectedDate]);

  const handleApply = useCallback(() => {
    let y = year;
    if (y.length === 2) y = "20" + y; 
    else if (y.length !== 4) y = new Date().getFullYear().toString(); 

    const finalMonth = Math.min(Math.max(Number(month) || 1, 1), 12);
    const finalDay = Math.min(Math.max(Number(day) || 1, 1), 31);
    
    const formatted = `${y}-${String(finalMonth).padStart(2, "0")}-${String(finalDay).padStart(2, "0")}`;
    
    onChange(formatted);
    setIsOpen(false);
    setActiveField(null);
  }, [year, month, day, onChange]);

  const handleToday = () => {
    const now = new Date();
    const y = String(now.getFullYear());
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    onChange(`${y}-${m}-${d}`);
    setIsOpen(false);
  };

  const handleInputChange = (
    e: React.ChangeEvent<HTMLInputElement>, 
    field: FieldType, 
    maxLength: number, 
    nextRef: React.RefObject<HTMLInputElement | null> | null
  ) => {
    const val = e.target.value.replace(/\D/g, ""); 
    
    if (field === "year") setYear(val);
    if (field === "month") setMonth(val);
    if (field === "day") setDay(val);

    if (val.length === maxLength && nextRef?.current) {
      nextRef.current.focus();
    }
  };

  const handleKeyDown = (
    e: React.KeyboardEvent<HTMLInputElement>,
    prevRef: React.RefObject<HTMLInputElement | null> | null
  ) => {
    if (e.key === "Enter") {
      handleApply();
    } else if (e.key === "Backspace" && e.currentTarget.value === "" && prevRef?.current) {
      prevRef.current.focus();
    }
  };

  const openField = (field: FieldType) => {
    setIsOpen(true);
    setActiveField(field);
  };

  const handleKeypadClick = (num: string) => {
    if (!activeField) return;

    if (activeField === "year") {
      setYear(prev => {
        const next = prev.length >= 4 ? num : prev + num;
        if (next.length === 4) monthRef.current?.focus();
        return next;
      });
    } else if (activeField === "month") {
      setMonth(prev => {
        const next = prev.length >= 2 ? num : prev + num;
        if (next.length === 2) dayRef.current?.focus();
        return next;
      });
    } else if (activeField === "day") {
      setDay(prev => prev.length >= 2 ? num : prev + num);
    }
  };

  const handleBackspace = () => {
    if (activeField === "year") setYear(prev => prev.slice(0, -1));
    else if (activeField === "month") setMonth(prev => prev.slice(0, -1));
    else if (activeField === "day") setDay(prev => prev.slice(0, -1));
  };

  return (
    <div className={`relative flex items-center gap-4 ${isHeaderMode ? "" : "mb-6"}`}>
      {isOpen && <div className="fixed inset-0 z-20" onClick={handleApply}></div>}

      <div className="flex flex-col relative z-10">
        {/* 🌟 헤더 모드일 때는 라벨을 숨겨 공간 절약 */}
        {!isHeaderMode && (
          <span className="text-[10px] font-black text-slate-300 uppercase tracking-widest ml-1 mb-1">Timeline Date</span>
        )}
        
        <div className={`flex items-baseline text-4xl font-black tracking-tighter ${darkMode ? "text-[#E0E0E0]" : "text-slate-800"}`}>
          <input
            ref={yearRef} value={year}
            onChange={(e) => handleInputChange(e, "year", 4, monthRef)}
            onFocus={() => openField("year")}
            onKeyDown={(e) => handleKeyDown(e, null)}
            placeholder="YYYY" maxLength={4} inputMode="numeric"
            className={`w-[90px] bg-transparent outline-none text-center transition-colors ${
              darkMode
                ? "placeholder:text-[#5C6478] hover:text-[#5EBFB5] focus:text-[#5EBFB5]"
                : "placeholder:text-slate-200 hover:text-mint-500 focus:text-mint-500"
            }`}
          />
          <span className={`mx-1 pb-1 ${darkMode ? "text-[#5C6478]" : "text-slate-300"}`}>.</span>

          <input
            ref={monthRef} value={month}
            onChange={(e) => handleInputChange(e, "month", 2, dayRef)}
            onFocus={() => openField("month")}
            onKeyDown={(e) => handleKeyDown(e, yearRef)}
            placeholder="MM" maxLength={2} inputMode="numeric"
            className={`w-[60px] bg-transparent outline-none text-center transition-colors ${
              darkMode
                ? "placeholder:text-[#5C6478] hover:text-[#5EBFB5] focus:text-[#5EBFB5]"
                : "placeholder:text-slate-200 hover:text-mint-500 focus:text-mint-500"
            }`}
          />
          <span className={`mx-1 pb-1 ${darkMode ? "text-[#5C6478]" : "text-slate-300"}`}>.</span>

          <input
            ref={dayRef} value={day}
            onChange={(e) => handleInputChange(e, "day", 2, null)}
            onFocus={() => openField("day")}
            onKeyDown={(e) => handleKeyDown(e, monthRef)}
            placeholder="DD" maxLength={2} inputMode="numeric"
            className={`w-[60px] bg-transparent outline-none text-center transition-colors ${
              darkMode
                ? "placeholder:text-[#5C6478] hover:text-[#5EBFB5] focus:text-[#5EBFB5]"
                : "placeholder:text-slate-200 hover:text-mint-500 focus:text-mint-500"
            }`}
          />
        </div>
      </div>

      <button
        onClick={handleToday}
        className={`${isHeaderMode ? "mt-1" : "mt-4"} px-3 py-1.5 rounded-full text-[11px] font-black transition-all uppercase tracking-tighter shrink-0 relative z-10 ${
          darkMode
            ? "bg-white/[0.06] text-[#9098A8] hover:bg-[#5EBFB5]/15 hover:text-[#5EBFB5] border border-white/[0.08]"
            : "bg-slate-100 text-slate-500 hover:bg-mint-50 hover:text-mint-600"
        }`}
      >
        Today
      </button>

      {/* 키패드 팝업 */}
      {isOpen && (
        <div className={`absolute top-24 left-0 border shadow-2xl rounded-[2rem] p-6 z-[500] animate-in fade-in slide-in-from-top-2 duration-200 ${
          darkMode
            ? "bg-[#1A1D28] border-white/[0.08] shadow-black/60"
            : "bg-white border-slate-100"
        }`}>
          <div className="grid grid-cols-3 gap-3">
            {[1, 2, 3, 4, 5, 6, 7, 8, 9].map(n => (
              <button
                key={n}
                onClick={() => handleKeypadClick(String(n))}
                className={`w-14 h-14 rounded-2xl text-xl font-bold transition-all active:scale-90 ${
                  darkMode
                    ? "bg-white/[0.05] text-[#E0E0E0] border border-white/[0.07] hover:bg-[#5EBFB5]/20 hover:text-[#5EBFB5] hover:border-[#5EBFB5]/30"
                    : "bg-slate-50 text-slate-700 hover:bg-mint-500 hover:text-white"
                }`}
              >
                {n}
              </button>
            ))}
            <button
              onClick={handleBackspace}
              className={`w-14 h-14 rounded-2xl text-lg font-bold transition-all active:scale-90 ${
                darkMode
                  ? "bg-red-500/10 text-red-400 border border-red-500/20 hover:bg-red-500/20"
                  : "bg-red-50 text-red-500 hover:bg-red-500 hover:text-white"
              }`}
            >
              ←
            </button>
            <button
              onClick={() => handleKeypadClick("0")}
              className={`w-14 h-14 rounded-2xl text-xl font-bold transition-all active:scale-90 ${
                darkMode
                  ? "bg-white/[0.05] text-[#E0E0E0] border border-white/[0.07] hover:bg-[#5EBFB5]/20 hover:text-[#5EBFB5] hover:border-[#5EBFB5]/30"
                  : "bg-slate-50 text-slate-700 hover:bg-mint-500 hover:text-white"
              }`}
            >
              0
            </button>
            <button
              onClick={handleApply}
              className={`w-14 h-14 rounded-2xl text-sm font-black transition-all active:scale-95 ${
                darkMode
                  ? "bg-[#5EBFB5] text-[#0D0F16] hover:bg-[#4AAAA0] shadow-[0_0_16px_rgba(94,191,181,0.3)]"
                  : "bg-slate-900 text-white hover:bg-slate-800"
              }`}
            >
              OK
            </button>
          </div>
          <p className={`text-[10px] text-center mt-4 font-bold uppercase tracking-widest ${
            darkMode ? "text-[#5C6478]" : "text-slate-300"
          }`}>
            Editing {activeField?.toUpperCase()}
          </p>
        </div>
      )}
    </div>
  );
}