import { useState, useEffect } from "react";
import { Schedule } from "@/types/schedule";
import { LayoutInfo } from "./Timeline";
import { Star } from "lucide-react";

interface Props {
  time: string;
  schedules: Schedule[];
  layoutMap: Record<string, LayoutInfo>;
  onDoubleClick: (s: Schedule) => void;
  onRate: (id: string, rating: number, note?: string) => void;
}

function ScheduleBlock({
  schedule,
  layout,
  onDoubleClick,
  onRate,
}: {
  schedule: Schedule;
  layout: LayoutInfo;
  onDoubleClick: (s: Schedule) => void;
  onRate: (id: string, rating: number, note?: string) => void;
}) {
  const [isCompleted,  setIsCompleted]  = useState(false);
  const [isLive,       setIsLive]       = useState(false);
  const [isRatingMode, setIsRatingMode] = useState(false);
  const [hoverScore,   setHoverScore]   = useState(0);
  const [selectedScore, setSelectedScore] = useState(0);
  const [ratingNote,   setRatingNote]   = useState("");

  useEffect(() => {
    const check = () => {
      const now          = new Date();
      const currentFloat = now.getHours() + now.getMinutes() / 60;
      const endFloat     = schedule.hour + schedule.duration;
      let   isPast       = false;

      if (schedule.date) {
        const endH    = Math.floor(endFloat);
        const endM    = Math.round((endFloat % 1) * 60);
        const endDate = new Date(
          `${schedule.date}T${String(endH).padStart(2, "00")}:${String(endM).padStart(2, "00")}:00`,
        );
        isPast = now > endDate;
      } else {
        isPast = currentFloat >= endFloat;
      }

      setIsCompleted(isPast || Number(schedule.rating) > 0);
      setIsLive(!isPast && currentFloat >= schedule.hour && currentFloat < endFloat);
    };

    check();
    const id = setInterval(check, 60_000);
    return () => clearInterval(id);
  }, [schedule]);

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>, i: number) => {
    const rect       = e.currentTarget.getBoundingClientRect();
    const isLeftHalf = e.clientX - rect.left < rect.width / 2;
    setHoverScore(i * 2 + (isLeftHalf ? 1 : 2));
  };

  // 자정(24h)을 넘어가는 일정은 표시 높이만 캡핑 — 시작 날짜 기준으로 표시
  const displayDuration = Math.min(schedule.duration, 24 - schedule.hour);
  // 블록이 시작하는 행의 분수 부분(0~1) × 100 = top %
  const topPercent = (schedule.hour % 1) * 100;
  // 1px 테두리를 넘는 횟수: 블록이 몇 개의 행 경계를 넘는지
  const bordersCrossed = Math.ceil((schedule.hour % 1) + displayDuration) - 1;

  const showRatingUI   = isCompleted && isRatingMode;
  const showInsightFull = schedule.duration >= 1.25;
  const showInsightCTA  = schedule.duration >= 0.5 && schedule.duration < 1.25;

  // 현재 표시할 점수 (hover > 선택 > 저장된 값 순)
  const activeScore = hoverScore > 0
    ? hoverScore
    : (selectedScore || (schedule.rating ? schedule.rating * 2 : 0));

  // ── 블록 배경 / 테두리 ─────────────────────────────────────────────
  let blockBg = "";
  if (showRatingUI)     blockBg = "bg-[#1A1D28] border-amber-400/50 shadow-[0_0_20px_rgba(251,191,36,0.1)]";
  else if (isLive)      blockBg = "bg-[#5EBFB5]/[0.09] border-[#5EBFB5]/35 shadow-[0_0_16px_rgba(94,191,181,0.1)]";
  else if (isCompleted) blockBg = "bg-white/[0.03] border-white/[0.06]";
  else                  blockBg = "bg-[#1A1D28]/80 border-white/[0.09] hover:border-white/[0.14] hover:bg-[#1A1D28]";

  const accentColor = isLive ? "bg-[#5EBFB5]" : isCompleted ? "bg-[#3A3F52]" : "bg-[#5EBFB5]/50";

  return (
    <div
      onDoubleClick={() => onDoubleClick(schedule)}
      onClick={() => { if (isCompleted && !isRatingMode) setIsRatingMode(true); }}
      style={{
        top:    `${topPercent}%`,
        height: `calc(${displayDuration * 100}% + ${bordersCrossed}px)`,
        width:  `calc(${layout.width}% - 10px)`,
        left:   `${layout.left}%`,
      }}
      className={`absolute px-4 py-3 rounded-2xl border transition-all duration-300 z-20 cursor-pointer overflow-hidden flex flex-col ${blockBg}`}
    >
      {/* 왼쪽 accent 라인 */}
      <div className={`absolute top-0 left-0 w-1 h-full rounded-l-2xl ${accentColor}`} />

      {showRatingUI ? (
        /* ── 별점 + 메모 UI (좌: 별점, 우: 텍스트) ──────────── */
        <div
          className="flex-1 flex flex-col gap-2 overflow-hidden"
          onClick={(e) => e.stopPropagation()}
        >
          <p className="text-[10px] font-bold text-[#9098A8] shrink-0 text-center">이 시간, 어떠셨나요?</p>

          {/* 좌우 분할: 별점 | 텍스트 */}
          <div className="flex gap-3 flex-1 min-h-0">
            {/* 좌: 별 + 점수 */}
            <div className="flex flex-col items-center gap-1 shrink-0" onMouseLeave={() => setHoverScore(0)}>
              <div className="flex gap-0.5">
                {[0, 1, 2, 3, 4].map((i) => {
                  const cur = hoverScore > 0 ? hoverScore : (selectedScore || (schedule.rating ? schedule.rating * 2 : 0));
                  let fill  = "0%";
                  if (cur >= (i + 1) * 2) fill = "100%";
                  else if (cur === i * 2 + 1) fill = "50%";
                  return (
                    <div
                      key={i}
                      className="relative cursor-pointer w-6 h-6 hover:scale-110 transition-transform"
                      onMouseMove={(e) => handleMouseMove(e, i)}
                      onClick={() => setSelectedScore(hoverScore || (i + 1) * 2)}
                    >
                      <Star size={24} className="absolute top-0 left-0 text-white/[0.1]" strokeWidth={1} />
                      <div
                        className="absolute top-0 left-0 h-full overflow-hidden pointer-events-none"
                        style={{ width: fill }}
                      >
                        <Star size={24} className="fill-amber-400 text-amber-400" strokeWidth={1} />
                      </div>
                    </div>
                  );
                })}
              </div>
              <p className="text-[9px] font-bold text-amber-400">
                {activeScore > 0 ? `${(activeScore / 2).toFixed(1)}점` : "선택"}
              </p>
            </div>

            {/* 우: 텍스트 메모 */}
            <textarea
              className="flex-1 min-h-0 bg-white/[0.05] border border-white/[0.1] rounded-xl px-2.5 py-2 text-[10px] text-[#9098A8] placeholder-[#5C6478] resize-none focus:outline-none focus:border-amber-400/40 transition-colors"
              placeholder="한 줄 메모 (선택)"
              value={ratingNote}
              onChange={(e) => setRatingNote(e.target.value)}
            />
          </div>

          {/* 취소 / 저장 버튼 */}
          <div className="flex gap-2 shrink-0">
            <button
              onClick={() => setIsRatingMode(false)}
              className="flex-1 text-[10px] font-bold text-[#5C6478] bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] rounded-xl py-1.5 transition-colors"
            >
              취소
            </button>
            <button
              disabled={activeScore === 0}
              onClick={() => {
                if (activeScore > 0) {
                  onRate(String(schedule.id), activeScore / 2, ratingNote || undefined);
                  setIsRatingMode(false);
                }
              }}
              className="flex-1 text-[10px] font-black text-amber-400 bg-amber-400/10 hover:bg-amber-400/20 border border-amber-400/30 rounded-xl py-1.5 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
            >
              저장
            </button>
          </div>
        </div>
      ) : (
        /* ── 일정 내용 ────────────────────────────────────── */
        <>
          {/* 상단: 시간범위 + 배지들 (shrink-0: 절대 압축 불가) */}
          <div className="shrink-0 flex items-center justify-between mb-1 pl-2">
            <span className="text-[10px] font-mono text-[#9098A8]">{schedule.timeStr}</span>
            <div className="flex items-center gap-1.5">
              {Number(schedule.rating) > 0 && (
                <span className="text-[9px] font-black text-amber-400 bg-amber-400/15 px-1.5 py-0.5 rounded-full">
                  ★ {Number(schedule.rating).toFixed(1)}
                </span>
              )}
              {isLive && (
                <span className="flex items-center gap-1 text-[9px] font-black text-[#5EBFB5] bg-[#5EBFB5]/15 px-1.5 py-0.5 rounded-full">
                  <span className="w-1.5 h-1.5 rounded-full bg-[#5EBFB5] animate-pulse inline-block" />
                  LIVE
                </span>
              )}
            </div>
          </div>

          {/* 제목 (shrink-0 + truncate: 절대 잘리지 않고 말줄임표만) */}
          <h3 className={`shrink-0 pl-2 text-sm font-bold truncate ${
            isLive ? "text-white" : isCompleted ? "text-[#5C6478]" : "text-[#E0E0E0]"
          }`}>
            {schedule.title}
          </h3>

          {/* 위치 (shrink-0 + truncate) */}
          {schedule.location && (
            <p className="shrink-0 pl-2 text-[10px] text-[#5C6478] truncate mt-0.5">
              📍 {schedule.location}
              {schedule.withWho ? ` · ${schedule.withWho}` : ""}
            </p>
          )}

          {/* duration >= 1.25h: 인사이트 전문 (flex-1로 남은 공간 전부) */}
          {schedule.insight && showInsightFull && (
            <div className="mt-2 pl-2 flex-1 overflow-hidden">
              <div className="h-full bg-white/[0.04] rounded-xl p-2.5 border border-white/[0.05] overflow-y-auto">
                <p className="text-[8px] font-black text-[#5EBFB5] uppercase tracking-wider mb-1">
                  ✦ INSIGHT
                </p>
                <p className="text-[10px] leading-relaxed text-[#9098A8]">
                  {schedule.insight}
                </p>
              </div>
            </div>
          )}

          {/* 0.5h ≤ duration < 1.25h: 더블클릭 CTA (shrink-0) */}
          {schedule.insight && showInsightCTA && (
            <div className="shrink-0 mt-1.5 pl-2">
              <div className="bg-white/[0.03] rounded-xl px-3 py-1.5 border border-white/[0.05] flex items-center gap-2">
                <span className="text-[8px] font-black text-[#5EBFB5]">✦</span>
                <p className="text-[9px] font-bold text-[#5C6478]">더블클릭 · 인사이트 보기</p>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default function TimelineRow({ time, schedules, layoutMap, onDoubleClick, onRate }: Props) {
  return (
    <div className="flex gap-6 h-28 border-b border-white/[0.04] items-start relative group">
      {/* 시간 라벨 */}
      <div className="w-14 pt-2 text-right text-[11px] font-mono text-[#3A3F52] group-hover:text-[#5EBFB5] transition-colors shrink-0">
        {time}
      </div>
      {/* 블록 컨테이너 */}
      <div className="flex-1 h-full relative">
        <div className="absolute inset-0 rounded-xl hover:bg-white/[0.01] transition-colors" />
        {schedules.map((s) => {
          const layout = layoutMap[String(s.id)] ?? { width: 100, left: 0 };
          return (
            <ScheduleBlock
              key={s.id}
              schedule={s}
              layout={layout}
              onDoubleClick={onDoubleClick}
              onRate={onRate}
            />
          );
        })}
      </div>
    </div>
  );
}
