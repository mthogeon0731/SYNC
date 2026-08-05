"use client";

import { useState, useRef, useEffect } from "react";
import { createPortal } from "react-dom";
import { Check, X, Clock } from "lucide-react";
import { ScheduleSuggestion } from "@/types/schedule";

interface Props {
  suggestion:  ScheduleSuggestion;
  onAccept:    (suggestion: ScheduleSuggestion, hour: number) => void;
  onDismiss:   (originalId: string) => void;
}

function floatToTimeStr(h: number): string {
  const hour = Math.floor(h) % 24;
  const min  = Math.round((h % 1) * 60);
  return `${String(hour).padStart(2, "0")}:${String(min).padStart(2, "0")}`;
}

function timeStrToFloat(t: string): number {
  const [h, m] = t.split(":").map(Number);
  return h + (m || 0) / 60;
}

export default function GhostBlock({ suggestion, onAccept, onDismiss }: Props) {
  const [isOpen, setIsOpen]           = useState(false);
  const [isEditingTime, setIsEditingTime] = useState(false);
  const [editedTime, setEditedTime]   = useState(floatToTimeStr(suggestion.suggested_hour));
  const [isMounted, setIsMounted]     = useState(false);
  const [popoverPos, setPopoverPos]   = useState<{ top: number; left: number } | null>(null);
  const blockRef = useRef<HTMLDivElement>(null);

  useEffect(() => { setIsMounted(true); }, []);

  const topRem    = suggestion.suggested_hour * 7;
  const heightRem = suggestion.duration * 7;

  const handleBlockClick = () => {
    if (!blockRef.current) return;
    const rect = blockRef.current.getBoundingClientRect();
    // 팝오버를 블록 아래에, 화면 아래 벗어나면 위에 배치
    const spaceBelow = window.innerHeight - rect.bottom;
    const popTop = spaceBelow > 200 ? rect.bottom + 8 : rect.top - 208;
    setPopoverPos({ top: popTop, left: Math.min(rect.left, window.innerWidth - 280) });
    setIsOpen(true);
  };

  const handleClose = () => {
    setIsOpen(false);
    setIsEditingTime(false);
    setEditedTime(floatToTimeStr(suggestion.suggested_hour));
  };

  const handleAccept = () => {
    onAccept(suggestion, timeStrToFloat(editedTime));
    handleClose();
  };

  const popoverContent = isOpen && isMounted && popoverPos ? createPortal(
    <>
      {/* 백드롭 */}
      <div className="fixed inset-0 z-[200]" onClick={handleClose} />
      {/* 팝오버 */}
      <div
        className="fixed z-[201] w-64 bg-[#1A1D28] border border-white/[0.1] rounded-2xl p-4 shadow-2xl shadow-black/70 animate-in fade-in slide-in-from-top-1 duration-150"
        style={{ top: popoverPos.top, left: popoverPos.left }}
      >
        {/* 제목 + 이유 */}
        <p className="text-[11px] font-bold text-[#E0E0E0] truncate mb-1">
          {suggestion.title}
        </p>
        <p className="text-[9px] text-[#5C6478] leading-relaxed mb-3">
          {suggestion.reason}
        </p>

        {/* 시간 표시 / 수정 인풋 */}
        {isEditingTime ? (
          <div className="flex items-center gap-2 mb-3">
            <input
              type="time"
              value={editedTime}
              onChange={(e) => setEditedTime(e.target.value)}
              autoFocus
              className="flex-1 bg-[#12141C] border border-[#5EBFB5]/30 rounded-xl px-3 py-1.5 text-[11px] text-[#E0E0E0] font-mono focus:outline-none focus:border-[#5EBFB5]/60 transition-colors"
            />
            <button
              onClick={() => setIsEditingTime(false)}
              className="text-[9px] text-[#5C6478] hover:text-[#9098A8] transition-colors shrink-0"
            >
              취소
            </button>
          </div>
        ) : (
          <p className="text-[10px] font-mono text-[#5EBFB5] mb-3">
            추천 시간: {floatToTimeStr(suggestion.suggested_hour)} · {suggestion.duration}h
          </p>
        )}

        {/* 액션 버튼 */}
        <div className="flex gap-2">
          <button
            onClick={handleAccept}
            className="flex-1 flex items-center justify-center gap-1.5 bg-[#5EBFB5]/15 hover:bg-[#5EBFB5]/25 border border-[#5EBFB5]/30 text-[#5EBFB5] text-[10px] font-black rounded-xl py-2 transition-all"
          >
            <Check size={11} />
            수락
          </button>
          <button
            onClick={() => setIsEditingTime(true)}
            className="flex-1 flex items-center justify-center gap-1.5 bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] text-[#9098A8] text-[10px] font-black rounded-xl py-2 transition-all"
          >
            <Clock size={11} />
            시간 수정
          </button>
          <button
            onClick={() => { onDismiss(suggestion.original_id); handleClose(); }}
            className="flex items-center justify-center bg-red-500/[0.08] hover:bg-red-500/[0.18] border border-red-500/20 text-red-400/80 rounded-xl px-3 py-2 transition-all"
          >
            <X size={11} />
          </button>
        </div>
      </div>
    </>,
    document.body,
  ) : null;

  return (
    <>
      <div
        ref={blockRef}
        className="absolute z-[15] pointer-events-auto"
        style={{
          top:    `${topRem}rem`,
          height: `${heightRem}rem`,
          left:   "5rem",
          right:  "1rem",
        }}
      >
        <div
          onClick={handleBlockClick}
          className={`w-full h-full rounded-2xl border border-dashed cursor-pointer overflow-hidden flex flex-col justify-between px-4 py-2 transition-all duration-200 group
            ${isOpen
              ? "border-[#5EBFB5]/70 bg-[#5EBFB5]/[0.12] shadow-[0_0_20px_rgba(94,191,181,0.12)]"
              : "border-[#5EBFB5]/30 bg-[#5EBFB5]/[0.04] hover:border-[#5EBFB5]/55 hover:bg-[#5EBFB5]/[0.08]"
            }`}
        >
          {/* 왼쪽 accent 라인 */}
          <div className="absolute top-0 left-0 w-0.5 h-full rounded-l-2xl bg-[#5EBFB5]/40" />

          <div className="pl-2">
            <p className="text-[8px] font-black text-[#5EBFB5]/60 uppercase tracking-widest">
              💡 Ghost Block
            </p>
            <p className="text-[13px] font-bold text-[#E0E0E0]/60 truncate mt-0.5">
              {suggestion.title}
            </p>
          </div>

          {heightRem >= 3 && (
            <p className="pl-2 text-[9px] text-[#9098A8]/60 line-clamp-2 leading-relaxed">
              {suggestion.reason}
            </p>
          )}

          <p className="pl-2 text-[9px] font-mono text-[#5EBFB5]/40">
            {floatToTimeStr(suggestion.suggested_hour)} · {suggestion.duration}h 추천
          </p>
        </div>
      </div>

      {popoverContent}
    </>
  );
}
