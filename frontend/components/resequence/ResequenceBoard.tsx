"use client";
// Reflection 보드 — 그날 실제 일정(왼쪽)을 이상적인 순서(오른쪽)로 끌어 놓거나 → 로 옮기고, 그 순서를 Ghost Block 선호로 학습시킨다

import { useEffect, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  PointerSensor,
  rectIntersection,
  useDndContext,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import Button from "@/components/ui/Button";
import { authFetch, API_BASE } from "@/lib/authFetch";
import { useDate } from "@/contexts/DateContext";
import { durLabel, fmtHour, satColor } from "@/lib/schedule";

interface Schedule {
  id: string;
  title: string;
  hour: number;
  duration: number;
  category: string;
  rating?: number;
}

// GET /api/schedules 응답 행(snake_case) 중 보드가 쓰는 필드
interface DbSchedule {
  id: string | number;
  title: string;
  hour: number;
  duration: number;
  category?: string | null;
  rating?: number | null;
}

const mapDb = (item: DbSchedule): Schedule => ({
  id:       String(item.id),
  title:    item.title,
  hour:     item.hour,
  duration: item.duration,
  category: item.category ?? "",
  rating:   item.rating ?? undefined,
});

/** "08:30–09:00 · 업무 · 30분" */
const meta = (s: Schedule) =>
  [`${fmtHour(s.hour)}–${fmtHour(s.hour + s.duration)}`, s.category, durLabel(s.duration)].filter(Boolean).join(" · ");

const CARD = "flex items-center gap-3 px-3.5 py-3 rounded-lg bg-raised border";
// 카드 안 버튼을 누를 때 카드 끌기가 시작되지 않게 — 버튼의 Enter·Space가 카드로 올라가면 키보드 끌기가 켜지고 클릭이 막힌다
const stopDrag = { onPointerDown: (e: PointerEvent) => e.stopPropagation(), onKeyDown: (e: KeyboardEvent) => e.stopPropagation() };

function Grip() {
  return (
    <span aria-hidden="true" className="flex-none grid grid-cols-[3px_3px] gap-[3px]">
      {Array.from({ length: 6 }, (_, i) => <span key={i} className="size-[3px] bg-fg-4" />)}
    </span>
  );
}

function Index({ n }: { n: number }) {
  return (
    <span className="flex-none size-[26px] rounded-full border border-accent-line flex items-center justify-center text-[13px] font-semibold text-accent-ink tabular-nums">
      {n}
    </span>
  );
}

function Body({ title, sub }: { title: string; sub: string }) {
  return (
    <span className="flex-1 min-w-0">
      <span className="block truncate text-[15px] font-medium text-fg">{title}</span>
      <span className="block mt-0.5 text-[13px] text-fg-4 tabular-nums">{sub}</span>
    </span>
  );
}

function Head({ title, count }: { title: string; count: number | null }) {
  return (
    <div className="flex justify-between items-baseline pb-3 border-b border-line">
      <h2 className="text-[15px] font-semibold">{title}</h2>
      {count != null && <span className="text-[13px] text-fg-4 tabular-nums">{count}건</span>}
    </div>
  );
}

// ── 왼쪽: 실제 하루 카드 ─────────────────────────────────────────
function SourceCard({ s, placed, onAdd }: { s: Schedule; placed: boolean; onAdd: () => void }) {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({ id: `source-${s.id}`, disabled: placed });
  return (
    <div
      ref={setNodeRef}
      {...attributes}
      {...listeners}
      className={`${CARD} flex-none border-line touch-none transition-opacity duration-160 ${
        placed ? "opacity-45 cursor-default" : isDragging ? "opacity-45 cursor-grabbing" : "cursor-grab"
      }`}
    >
      <Grip />
      <Body title={s.title} sub={meta(s)} />
      {placed ? (
        <span className="text-[13px] text-fg-4">배치됨</span>
      ) : (
        <>
          {s.rating != null && s.rating > 0 && (
            <span className="flex items-center gap-1.5 text-[13px] text-fg-2 tabular-nums">
              <span aria-hidden="true" className="size-[9px] rounded-full" style={{ background: satColor(s.rating) }} />
              {s.rating.toFixed(1)}
            </span>
          )}
          <button
            type="button"
            title="이상적 순서 끝에 추가"
            aria-label={`${s.title} 이상적 순서 끝에 추가`}
            {...stopDrag}
            // 옮기면 이 버튼이 사라지므로 포커스를 카드에 남긴다 — 키보드로 다음 카드를 이어서 옮길 수 있게
            onClick={(e) => { const card = e.currentTarget.parentElement; onAdd(); card?.focus(); }}
            className="flex-none size-[30px] rounded-md border border-line-strong text-[15px] text-fg-2 hover:bg-hover transition-colors duration-150"
          >
            →
          </button>
        </>
      )}
    </div>
  );
}

// ── 오른쪽: 이상적인 순서 카드 ───────────────────────────────────
function IdealCard({ s, index, onUp, onDown, onRemove }: {
  s: Schedule;
  index: number;
  onUp: () => void;
  onDown: () => void;
  onRemove: () => void;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: `ideal-${s.id}` });
  const actions: [string, string, () => void][] = [["↑", "위로", onUp], ["↓", "아래로", onDown], ["✕", "빼기", onRemove]];
  return (
    <div
      ref={setNodeRef}
      {...attributes}
      {...listeners}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={`${CARD} flex-none border-accent-line cursor-grab touch-none ${isDragging ? "opacity-40" : ""}`}
    >
      <Index n={index + 1} />
      <Body title={s.title} sub={`원래 ${fmtHour(s.hour)}`} />
      <span className="flex gap-0.5">
        {actions.map(([icon, label, run]) => (
          <button
            key={label}
            type="button"
            title={label}
            aria-label={`${s.title} ${label}`}
            {...stopDrag}
            onClick={run}
            className="size-7 rounded-md text-[14px] text-fg-3 hover:bg-hover transition-colors duration-150"
          >
            {icon}
          </button>
        ))}
      </span>
    </div>
  );
}

// ── 오른쪽 놓는 자리 — 끄는 중 이 자리(또는 안의 카드) 위에 오면 강조 ──
function IdealZone({ empty, children }: { empty: boolean; children: ReactNode }) {
  const { setNodeRef } = useDroppable({ id: "ideal-dropzone" });
  const { active, over } = useDndContext();
  const hot = !!active && !!over && (over.id === "ideal-dropzone" || String(over.id).startsWith("ideal-"));
  return (
    <div
      ref={setNodeRef}
      className={`flex-1 min-h-0 overflow-y-auto my-3 p-2.5 flex flex-col gap-2 border border-dashed rounded-[10px] transition-[background-color,border-color] duration-160 ${
        hot ? "border-accent bg-accent-tint" : "border-line-strong"
      }`}
    >
      {empty ? (
        <div className="flex-1 flex items-center justify-center">
          <p className="text-center text-[14px] leading-[1.7] text-fg-3">
            왼쪽 일정을 이곳으로 끌어 오거나 → 를 누르세요.
            <br />
            위에서부터 하루를 보내고 싶은 순서대로 쌓입니다.
          </p>
        </div>
      ) : (
        children
      )}
    </div>
  );
}

// ── 메인 ─────────────────────────────────────────────────────────
export default function ResequenceBoard({ date: initialDate }: { date?: string }) {
  // 날짜 출처는 헤더와 같은 DateContext 하나 — 보드 로컬 state·서버 UTC 기본값과 어긋나던 문제 수정
  const { selectedDate: date, setSelectedDate } = useDate();
  const [source, setSource] = useState<Schedule[]>([]);
  const [ideal, setIdeal] = useState<Schedule[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [learn, setLearn] = useState<"idle" | "busy" | "done" | "error">("idle");

  // ?date= 로 들어오면 마운트 시 한 번 전역 날짜로 반영 — 형식이 잘못된 URL 값이 헤더·캘린더까지 퍼지지 않도록 검증
  useEffect(() => {
    if (typeof initialDate === "string" && /^\d{4}-\d{2}-\d{2}$/.test(initialDate)
        && !Number.isNaN(new Date(`${initialDate}T00:00:00`).getTime())) {
      setSelectedDate(initialDate);
    }
  }, [initialDate, setSelectedDate]);

  useEffect(() => {
    // 실패·늦게 온 이전 날짜 응답이 새 날짜 화면에 남지 않도록 비우고, 현재 date 응답만 반영
    let ignore = false;
    setLoading(true);
    setFailed(false);
    setSource([]);
    setIdeal([]);
    setLearn("idle");
    authFetch(`${API_BASE}/api/schedules?date=${date}`)
      .then((r) => {
        if (!r.ok) throw new Error(`일정 조회 실패 (${r.status})`);
        return r.json();
      })
      .then((data: DbSchedule[]) => {
        if (!ignore) setSource(data.map(mapDb).sort((a, b) => a.hour - b.hour));
      })
      .catch((e) => {
        console.error(e);
        if (!ignore) setFailed(true);
      })
      .finally(() => {
        if (!ignore) setLoading(false);
      });
    return () => { ignore = true; };
  }, [date]);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  // 순서가 실제로 바뀔 때만 학습 상태를 처음으로 — 학습 뒤 순서를 바꾸면 버튼이 다시 켜진다
  const changeIdeal = (next: Schedule[]) => {
    setIdeal(next);
    setLearn("idle");
  };
  const add = (s: Schedule, at = ideal.length) => {
    if (ideal.some((i) => i.id === s.id)) return;
    changeIdeal([...ideal.slice(0, at), s, ...ideal.slice(at)]);
  };
  const move = (from: number, to: number) => {
    if (to < 0 || to >= ideal.length) return;
    changeIdeal(arrayMove(ideal, from, to));
  };

  const handleDragStart = ({ active }: DragStartEvent) => setActiveId(String(active.id));

  const handleDragEnd = ({ active, over }: DragEndEvent) => {
    setActiveId(null);
    if (!over) return;
    const activeStr = String(active.id);
    const overStr = String(over.id);
    const overIdx = ideal.findIndex((s) => `ideal-${s.id}` === overStr);

    if (activeStr.startsWith("source-")) {
      const item = source.find((s) => `source-${s.id}` === activeStr);
      // 놓는 자리 빈 곳이면 끝에, 오른쪽 카드 위면 그 자리에 끼운다
      if (item && (overStr === "ideal-dropzone" || overIdx !== -1)) add(item, overIdx === -1 ? ideal.length : overIdx);
    } else if (activeStr !== overStr) {
      const oldIdx = ideal.findIndex((s) => `ideal-${s.id}` === activeStr);
      // 놓는 자리 빈 영역(마지막 카드 아래)에 놓으면 맨 끝으로
      const newIdx = overStr === "ideal-dropzone" ? ideal.length - 1 : overIdx;
      if (oldIdx !== -1 && newIdx !== -1 && oldIdx !== newIdx) move(oldIdx, newIdx);
    }
  };

  const handleLearn = async () => {
    if (ideal.length < 2 || learn === "busy" || learn === "done") return;
    setLearn("busy");
    try {
      const res = await authFetch(`${API_BASE}/api/resequence/learn`, {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body:    JSON.stringify({
          date,
          ideal_sequence: ideal.map((s, idx) => ({ id: s.id, position: idx })),
        }),
      });
      // 학습 중에 순서를 바꿨으면(idle) 그 결과로 덮지 않는다
      setLearn((cur) => (cur === "busy" ? (res.ok ? "done" : "error") : cur));
    } catch {
      setLearn((cur) => (cur === "busy" ? "error" : cur));
    }
  };

  const placed = new Set(ideal.map((s) => s.id));
  const active = activeId ? source.find((s) => `source-${s.id}` === activeId || `ideal-${s.id}` === activeId) ?? null : null;
  const activeIdx = active && activeId?.startsWith("ideal-") ? ideal.indexOf(active) : -1;
  const dayLabel = `${Number(date.slice(5, 7))}월 ${Number(date.slice(8, 10))}일`;

  const msg =
    learn === "done" ? "선호 순서를 저장했습니다. 다음 Ghost Block 제안부터 반영됩니다."
    : learn === "error" ? "학습 데이터를 저장하지 못했습니다. 다시 눌러 주세요."
    : ideal.length < 2 ? "두 개 이상 놓으면 학습시킬 수 있습니다."
    : `${ideal.length}건을 이 순서로 학습합니다.`;
  const msgColor = learn === "done" ? "text-accent-ink" : learn === "error" ? "text-danger" : "text-fg-3";

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={rectIntersection} // 겹칠 때만 over → 패널 밖에 놓으면 취소, 빈 영역은 놓는 자리
      onDragStart={handleDragStart}
      onDragEnd={handleDragEnd}
      onDragCancel={() => setActiveId(null)}
    >
      <div className="h-full flex flex-col">
        <div className="flex-1 min-h-0 grid grid-cols-2 gap-6">
          <section className="min-h-0 flex flex-col">
            <Head title="실제 하루" count={loading ? null : source.length} />
            <div className="flex-1 min-h-0 overflow-y-auto py-3 flex flex-col gap-2">
              {loading ? (
                [0, 1, 2].map((i) => <div key={i} className="flex-none h-[62px] rounded-lg bg-raised" />)
              ) : failed ? (
                <p className="py-5 text-[14px] text-fg-3">일정을 불러오지 못했습니다.</p>
              ) : source.length === 0 ? (
                <p className="py-5 text-[14px] text-fg-3">{dayLabel}에 기록된 일정이 없습니다.</p>
              ) : (
                source.map((s) => <SourceCard key={s.id} s={s} placed={placed.has(s.id)} onAdd={() => add(s)} />)
              )}
            </div>
          </section>

          <section className="min-h-0 flex flex-col">
            <Head title="이상적인 순서" count={ideal.length} />
            <IdealZone empty={ideal.length === 0}>
              <SortableContext items={ideal.map((s) => `ideal-${s.id}`)} strategy={verticalListSortingStrategy}>
                {ideal.map((s, i) => (
                  <IdealCard
                    key={s.id}
                    s={s}
                    index={i}
                    onUp={() => move(i, i - 1)}
                    onDown={() => move(i, i + 1)}
                    onRemove={() => changeIdeal(ideal.filter((x) => x.id !== s.id))}
                  />
                ))}
              </SortableContext>
            </IdealZone>
          </section>
        </div>

        <div className="flex-none flex items-center gap-4 pt-3.5 pb-5 border-t border-line">
          <span role="status" className={`text-[14px] ${msgColor}`}>{msg}</span>
          <Button
            variant="primary"
            disabled={ideal.length < 2 || learn === "busy" || learn === "done"}
            onClick={handleLearn}
            className="ml-auto h-[38px] px-5 text-[14px]"
          >
            {learn === "busy" ? "학습 중…" : learn === "done" ? "학습 완료" : "이 순서로 학습시키기"}
          </Button>
        </div>
      </div>

      {/* 끄는 카드는 기울이지 않고 그림자만. 드롭 애니메이션은 왼쪽 원래 카드로 되돌아가 '거절'처럼 보여서 끔 */}
      <DragOverlay dropAnimation={null}>
        {active && (
          <div className={`${CARD} shadow-pop cursor-grabbing ${activeIdx !== -1 ? "border-accent-line" : "border-line"}`}>
            {activeIdx !== -1 ? <Index n={activeIdx + 1} /> : <Grip />}
            <Body title={active.title} sub={activeIdx !== -1 ? `원래 ${fmtHour(active.hour)}` : meta(active)} />
          </div>
        )}
      </DragOverlay>
    </DndContext>
  );
}
