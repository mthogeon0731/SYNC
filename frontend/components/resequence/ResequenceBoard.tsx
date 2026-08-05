"use client";

import { useCallback, useEffect, useState } from "react";
import {
  DndContext,
  DragEndEvent,
  DragOverlay,
  DragStartEvent,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripVertical, X, Brain, ArrowRight, Clock } from "lucide-react";
import { authFetch } from "@/lib/authFetch";
import DateSelector from "@/components/DateSelector";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

interface Schedule {
  id: string;
  title: string;
  hour: number;
  duration: number;
  category?: string;
  rating?: number;
  timeStr: string;
}

const mapDb = (item: any): Schedule => ({
  id:       String(item.id),
  title:    item.title,
  hour:     item.hour,
  duration: item.duration,
  category: item.category ?? "",
  rating:   item.rating ?? undefined,
  timeStr:  item.time_str ?? "",
});

// ── 드래그 오버레이용 카드 (정적) ─────────────────────────────────
function GhostCard({ schedule }: { schedule: Schedule }) {
  return (
    <div className="flex items-center gap-3 px-4 py-3 rounded-2xl border bg-[#5EBFB5]/[0.12] border-[#5EBFB5]/40 shadow-2xl select-none rotate-1 scale-105">
      <GripVertical size={14} className="text-[#5EBFB5]/60 shrink-0" />
      <div className="w-0.5 h-7 rounded-full bg-[#5EBFB5]/60 shrink-0" />
      <div className="flex-1 min-w-0">
        <p className="text-sm font-bold truncate text-[#E0E0E0]">{schedule.title}</p>
        <p className="text-[10px] text-[#5C6478] truncate mt-0.5">
          {schedule.timeStr}{schedule.category ? ` · ${schedule.category}` : ""}
        </p>
      </div>
      {schedule.rating !== undefined && schedule.rating > 0 && (
        <span className="text-[9px] font-black text-amber-400 bg-amber-400/10 px-1.5 py-0.5 rounded-full shrink-0">
          ★ {schedule.rating.toFixed(1)}
        </span>
      )}
    </div>
  );
}

// ── 좌측: 소스 카드 (useDraggable, 카드 전체가 드래그 표면) ───────
function DraggableSourceCard({
  schedule,
  isMovedToIdeal,
}: {
  schedule: Schedule;
  isMovedToIdeal: boolean;
}) {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: `source-${schedule.id}`,
    disabled: isMovedToIdeal,
  });

  return (
    <div
      ref={setNodeRef}
      {...attributes}
      {...listeners}
      style={{ opacity: isDragging ? 0.15 : 1, touchAction: "none" }}
      className={`
        flex items-center gap-3 px-4 py-3 rounded-2xl border transition-all select-none
        ${isMovedToIdeal
          ? "bg-white/[0.02] border-white/[0.04] opacity-35 cursor-default"
          : "bg-[#1A1D28]/80 border-white/[0.09] cursor-grab active:cursor-grabbing hover:border-white/[0.16] hover:bg-[#1A1D28]"
        }
      `}
    >
      <GripVertical size={14} className={`shrink-0 ${isMovedToIdeal ? "text-[#2A2E3E]" : "text-[#3A3F52]"}`} />
      <div className={`w-0.5 h-7 rounded-full shrink-0 ${isMovedToIdeal ? "bg-white/[0.06]" : "bg-[#5EBFB5]/30"}`} />
      <div className="flex-1 min-w-0">
        <p className={`text-sm font-bold truncate ${isMovedToIdeal ? "text-[#3A3F52]" : "text-[#9098A8]"}`}>
          {schedule.title}
        </p>
        <p className="text-[10px] text-[#3A3F52] truncate mt-0.5">
          {schedule.timeStr}
          {schedule.category ? ` · ${schedule.category}` : ""}
          {schedule.duration ? ` · ${schedule.duration}h` : ""}
        </p>
      </div>
      {!isMovedToIdeal && schedule.rating !== undefined && schedule.rating > 0 && (
        <span className="text-[9px] font-black text-amber-400 bg-amber-400/10 px-1.5 py-0.5 rounded-full shrink-0">
          ★ {schedule.rating.toFixed(1)}
        </span>
      )}
      {isMovedToIdeal && (
        <span className="text-[9px] font-bold text-[#2A2E3E] shrink-0">배치됨</span>
      )}
    </div>
  );
}

// ── 우측: 정렬 카드 (useSortable, 카드 전체가 드래그 표면) ─────────
function SortableIdealCard({
  schedule,
  position,
  onRemove,
}: {
  schedule: Schedule;
  position: number;
  onRemove: () => void;
}) {
  const {
    attributes,
    listeners,
    setNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id: `ideal-${schedule.id}` });

  return (
    <div
      ref={setNodeRef}
      style={{
        transform: CSS.Transform.toString(transform),
        transition,
        opacity: isDragging ? 0.2 : 1,
        touchAction: "none",
      }}
      {...attributes}
      {...listeners}
      className="flex items-center gap-3 px-4 py-3 rounded-2xl border transition-colors select-none bg-[#5EBFB5]/[0.08] border-[#5EBFB5]/25 cursor-grab active:cursor-grabbing"
    >
      {/* 순서 번호 배지 */}
      <div className="w-5 h-5 rounded-full bg-[#5EBFB5]/20 border border-[#5EBFB5]/40 flex items-center justify-center shrink-0">
        <span className="text-[9px] font-black text-[#5EBFB5]">{position + 1}</span>
      </div>
      <div className="w-0.5 h-7 rounded-full bg-[#5EBFB5]/60 shrink-0" />
      <div className="flex-1 min-w-0">
        <p className="text-sm font-bold truncate text-[#E0E0E0]">{schedule.title}</p>
        <p className="text-[10px] text-[#5C6478] truncate mt-0.5">
          {schedule.timeStr}
          {schedule.category ? ` · ${schedule.category}` : ""}
          {schedule.duration ? ` · ${schedule.duration}h` : ""}
        </p>
      </div>
      {schedule.rating !== undefined && schedule.rating > 0 && (
        <span className="text-[9px] font-black text-amber-400 bg-amber-400/10 px-1.5 py-0.5 rounded-full shrink-0">
          ★ {schedule.rating.toFixed(1)}
        </span>
      )}
      {/* 제거 버튼 — stopPropagation으로 드래그 이벤트와 분리 */}
      <button
        onPointerDown={(e) => e.stopPropagation()}
        onClick={(e) => { e.stopPropagation(); onRemove(); }}
        className="text-[#3A3F52] hover:text-white/70 transition-colors shrink-0 z-10"
      >
        <X size={13} />
      </button>
    </div>
  );
}

// ── 우측 드롭존 ───────────────────────────────────────────────────
function IdealDropzone({
  idealSchedules,
  onRemove,
}: {
  idealSchedules: Schedule[];
  onRemove: (id: string) => void;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: "ideal-dropzone" });

  return (
    <div
      ref={setNodeRef}
      className={`
        h-full rounded-xl border-2 border-dashed transition-all
        ${isOver
          ? "border-[#5EBFB5]/50 bg-[#5EBFB5]/[0.04]"
          : "border-white/[0.06]"}
      `}
    >
      <SortableContext
        items={idealSchedules.map((s) => `ideal-${s.id}`)}
        strategy={verticalListSortingStrategy}
      >
        {idealSchedules.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center gap-3 text-center px-6">
            <div className={`w-12 h-12 rounded-2xl border flex items-center justify-center transition-all ${
              isOver ? "bg-[#5EBFB5]/10 border-[#5EBFB5]/30" : "bg-white/[0.03] border-white/[0.06]"
            }`}>
              <ArrowRight size={20} className={isOver ? "text-[#5EBFB5]" : "text-[#3A3F52]"} />
            </div>
            <p className={`text-sm font-bold transition-colors ${isOver ? "text-[#5EBFB5]" : "text-[#3A3F52]"}`}>
              {isOver ? "여기에 놓으세요" : "좌측 블록을 여기로"}
            </p>
            <p className="text-[10px] text-[#2A2E3E]">
              드래그해서 이상적인 순서를 완성하세요
            </p>
          </div>
        ) : (
          <div className="flex flex-col gap-2 p-2">
            {idealSchedules.map((s, idx) => (
              <SortableIdealCard
                key={s.id}
                schedule={s}
                position={idx}
                onRemove={() => onRemove(s.id)}
              />
            ))}
          </div>
        )}
      </SortableContext>
    </div>
  );
}

// ── 메인 컴포넌트 ─────────────────────────────────────────────────
export default function ResequenceBoard({ date: initialDate }: { date: string }) {
  const [date,            setDate]            = useState(initialDate);
  const [sourceSchedules, setSourceSchedules] = useState<Schedule[]>([]);
  const [idealSchedules,  setIdealSchedules]  = useState<Schedule[]>([]);
  const [activeId,        setActiveId]        = useState<string | null>(null);
  const [isLoading,       setIsLoading]       = useState(true);
  const [isSaving,        setIsSaving]        = useState(false);
  const [saveResult,      setSaveResult]      = useState<"idle" | "saved" | "error">("idle");

  useEffect(() => {
    setIsLoading(true);
    setIdealSchedules([]);
    setSaveResult("idle");
    authFetch(`${API}/api/schedules?date=${date}`)
      .then((r) => r.json())
      .then((data: any[]) => setSourceSchedules(data.map(mapDb).sort((a, b) => a.hour - b.hour)))
      .catch(console.error)
      .finally(() => setIsLoading(false));
  }, [date]);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const activeSchedule = activeId
    ? sourceSchedules.find(
        (s) => `source-${s.id}` === activeId || `ideal-${s.id}` === activeId,
      ) ?? null
    : null;

  const handleDragStart = useCallback(({ active }: DragStartEvent) => {
    setActiveId(String(active.id));
    setSaveResult("idle");
  }, []);

  const handleDragEnd = useCallback(
    ({ active, over }: DragEndEvent) => {
      setActiveId(null);
      if (!over) return;

      const activeStr = String(active.id);
      const overStr   = String(over.id);

      if (activeStr.startsWith("source-")) {
        // 좌 → 우
        const scheduleId = activeStr.slice("source-".length);
        if (idealSchedules.find((s) => s.id === scheduleId)) return;
        const item = sourceSchedules.find((s) => s.id === scheduleId);
        if (!item) return;

        setIdealSchedules((prev) => {
          if (overStr === "ideal-dropzone") return [...prev, item];
          const overScheduleId = overStr.startsWith("ideal-") ? overStr.slice("ideal-".length) : null;
          const overIdx = overScheduleId ? prev.findIndex((s) => s.id === overScheduleId) : -1;
          if (overIdx === -1) return [...prev, item];
          const next = [...prev];
          next.splice(overIdx, 0, item);
          return next;
        });
      } else if (activeStr.startsWith("ideal-")) {
        // 우 → 우 재정렬
        if (activeStr === overStr) return;
        if (!overStr.startsWith("ideal-")) return;
        setIdealSchedules((prev) => {
          const oldIdx = prev.findIndex((s) => `ideal-${s.id}` === activeStr);
          const newIdx = prev.findIndex((s) => `ideal-${s.id}` === overStr);
          if (oldIdx === -1 || newIdx === -1) return prev;
          return arrayMove(prev, oldIdx, newIdx);
        });
      }
    },
    [sourceSchedules, idealSchedules],
  );

  const handleRemove = useCallback((id: string) => {
    setIdealSchedules((prev) => prev.filter((s) => s.id !== id));
  }, []);

  const handleLearn = useCallback(async () => {
    if (isSaving || idealSchedules.length === 0) return;
    setIsSaving(true);
    setSaveResult("idle");
    try {
      const res = await authFetch(`${API}/api/resequence/learn`, {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body:    JSON.stringify({
          date,
          ideal_sequence: idealSchedules.map((s, idx) => ({ id: s.id, position: idx })),
        }),
      });
      setSaveResult(res.ok ? "saved" : "error");
    } catch {
      setSaveResult("error");
    } finally {
      setIsSaving(false);
    }
  }, [date, idealSchedules, isSaving]);

  return (
    <div className="h-full flex flex-col gap-4">
      {/* 날짜 선택기 */}
      <div className="shrink-0 px-1">
        <DateSelector selectedDate={date} onChange={setDate} isHeaderMode darkMode />
      </div>

      {isLoading ? (
        <div className="flex-1 flex items-center justify-center">
          <div className="w-6 h-6 border-2 border-[#5EBFB5]/40 border-t-[#5EBFB5] rounded-full animate-spin" />
        </div>
      ) : sourceSchedules.length === 0 ? (
        <div className="flex-1 flex flex-col items-center justify-center gap-3 text-center">
          <Clock size={28} className="text-[#3A3F52]" />
          <p className="text-sm font-bold text-[#3A3F52]">{date}에 기록된 일정이 없습니다</p>
        </div>
      ) : (
        <DndContext
          sensors={sensors}
          collisionDetection={closestCenter}
          onDragStart={handleDragStart}
          onDragEnd={handleDragEnd}
        >
          <div className="flex-1 min-h-0 flex flex-col gap-4">
            {/* 좌우 패널 */}
            <div className="flex-1 min-h-0 flex gap-4">
              {/* 좌측: 실제 하루 */}
              <div className="flex-1 min-w-0 flex flex-col bg-[#1A1D28]/50 backdrop-blur-xl border border-white/[0.06] rounded-2xl overflow-hidden">
                <div className="shrink-0 px-5 py-3.5 border-b border-white/[0.06] bg-[#1A1D28]/30 flex items-center gap-2.5">
                  <div className="w-1.5 h-1.5 rounded-full bg-[#5C6478]" />
                  <span className="text-[10px] font-bold text-[#5C6478] uppercase tracking-[0.2em]">실제 하루</span>
                  <span className="text-[9px] font-black text-[#5C6478] bg-white/[0.05] px-2 py-0.5 rounded-full ml-auto">
                    {sourceSchedules.length} blocks
                  </span>
                </div>
                <div className="flex-1 overflow-y-auto px-4 py-3 flex flex-col gap-2">
                  {sourceSchedules.map((s) => (
                    <DraggableSourceCard
                      key={s.id}
                      schedule={s}
                      isMovedToIdeal={!!idealSchedules.find((i) => i.id === s.id)}
                    />
                  ))}
                </div>
              </div>

              {/* 우측: 이상적 순서 */}
              <div className="flex-1 min-w-0 flex flex-col bg-[#1A1D28]/50 backdrop-blur-xl border border-white/[0.06] rounded-2xl overflow-hidden">
                <div className="shrink-0 px-5 py-3.5 border-b border-white/[0.06] bg-[#1A1D28]/30 flex items-center gap-2.5">
                  <div className="w-1.5 h-1.5 rounded-full bg-[#5EBFB5]" />
                  <span className="text-[10px] font-bold text-[#9098A8] uppercase tracking-[0.2em]">이상적 순서</span>
                  {idealSchedules.length > 0 && (
                    <span className="text-[9px] font-black text-[#5EBFB5] bg-[#5EBFB5]/10 px-2 py-0.5 rounded-full ml-auto">
                      {idealSchedules.length} 배치됨
                    </span>
                  )}
                </div>
                <div className="flex-1 overflow-y-auto px-4 py-3">
                  <IdealDropzone idealSchedules={idealSchedules} onRemove={handleRemove} />
                </div>
              </div>
            </div>

            {/* 하단 학습 버튼 */}
            <div className="shrink-0 flex items-center gap-4">
              <p className={`flex-1 text-[11px] font-bold transition-colors ${
                saveResult === "saved" ? "text-[#5EBFB5]"
                : saveResult === "error" ? "text-red-400"
                : "text-[#3A3F52]"
              }`}>
                {saveResult === "saved" ? "✦ Ghost Engine이 대표님의 선호도를 학습했습니다"
                : saveResult === "error" ? "저장에 실패했습니다. 다시 시도해 주세요."
                : "좌측 블록을 우측으로 드래그한 뒤 학습시키기를 누르세요"}
              </p>
              <button
                onClick={handleLearn}
                disabled={idealSchedules.length === 0 || isSaving || saveResult === "saved"}
                className={`
                  flex items-center gap-2.5 px-6 py-2.5 rounded-2xl text-sm font-black transition-all shrink-0
                  ${saveResult === "saved"
                    ? "bg-[#5EBFB5]/15 text-[#5EBFB5] border border-[#5EBFB5]/25 cursor-default"
                    : idealSchedules.length === 0 || isSaving
                    ? "bg-white/[0.04] text-[#3A3F52] border border-white/[0.06] cursor-not-allowed"
                    : "bg-[#5EBFB5] text-[#0D0F16] hover:bg-[#4AAAA0] active:scale-95 shadow-[0_0_20px_rgba(94,191,181,0.25)]"}
                `}
              >
                {isSaving
                  ? <div className="w-4 h-4 border-2 border-current/40 border-t-current rounded-full animate-spin" />
                  : <Brain size={15} />
                }
                {isSaving ? "학습 중…" : saveResult === "saved" ? "학습 완료" : "재배치 완료 및 학습시키기"}
              </button>
            </div>
          </div>

          <DragOverlay dropAnimation={{ duration: 180, easing: "ease" }}>
            {activeSchedule && <GhostCard schedule={activeSchedule} />}
          </DragOverlay>
        </DndContext>
      )}
    </div>
  );
}
