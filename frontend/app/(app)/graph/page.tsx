"use client";
// Graph 탭 — 첫 기록부터 지금까지의 지식 그래프(시간대·활동·사람·장소 × 만족도)를 레인 보기·표로 보여 주고, 넛지가 읽는 근거를 설명한다

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import Button from "@/components/ui/Button";
import Segmented from "@/components/ui/Segmented";
import GraphDetail from "@/components/graph/GraphDetail";
import GraphLanes from "@/components/graph/GraphLanes";
import GraphTable from "@/components/graph/GraphTable";
import { LANES, fullDate } from "@/components/graph/graphStyle";
import { useGraph } from "@/hooks/useGraph";
import type { GraphNode, GraphNodeType } from "@/types/graph";

const ALL_TYPES = LANES.map((l) => l.type);
const VIEWS = [{ value: "graph", label: "그래프" }, { value: "table", label: "표" }] as const;
// 검색어 일치는 공백·대소문자를 무시한 부분 일치 — 백엔드가 장소 키를 만드는 방식(공백 제거·소문자)과 같다
const norm = (s: string) => s.replace(/\s+/g, "").toLowerCase();

export default function GraphPage() {
  const router = useRouter();
  const { data, isError, isFetching, refetch } = useGraph();
  // 헤더 검색창이 넘긴 검색어.
  // ponytail: Suspense 없이 useSearchParams를 쓴다. 프리렌더 때 AuthGuard가 아무것도 그리지 않아 이 본문이 돌지 않으므로 next build가 통과한다.
  // AuthGuard가 바뀌어 build가 'Missing Suspense boundary with useSearchParams'로 멈추면 이 페이지를 <Suspense>로 감싼다
  const q = (useSearchParams().get("q") ?? "").trim();
  const [view, setView] = useState<"graph" | "table">(q ? "table" : "graph");
  const [types, setTypes] = useState<GraphNodeType[]>(ALL_TYPES);
  const [selectedId, setSelectedId] = useState<number | null>(null);

  // 새 검색어가 오면 모든 유형을 켠 표로 연다 — 꺼 둔 유형 칩이 결과를 숨기면 안 된다
  const [searched, setSearched] = useState(q);
  if (q !== searched) {
    setSearched(q);
    if (q) {
      setView("table");
      setTypes(ALL_TYPES);
    }
  }

  const byId = useMemo(() => new Map<number, GraphNode>((data?.nodes ?? []).map((n) => [n.id, n])), [data]);
  const count = (type: GraphNodeType) => data?.nodes.filter((n) => n.type === type).length ?? 0;
  const visibleNodes = data?.nodes.filter((n) => types.includes(n.type) && norm(n.label).includes(norm(q))) ?? [];
  const selected = selectedId != null ? byId.get(selectedId) ?? null : null;
  // 같은 노드·줄을 다시 누르면 선택을 푼다
  const select = (id: number) => setSelectedId((cur) => (cur === id ? null : id));

  // 최소 1개는 켜 둔다 — 모두 끄면 빈 화면이 '데이터 없음'처럼 보인다
  const toggleType = (type: GraphNodeType) =>
    setTypes((prev) => (prev.includes(type) ? (prev.length > 1 ? prev.filter((t) => t !== type) : prev) : ALL_TYPES.filter((t) => t === type || prev.includes(t))));

  const showMore = (type: GraphNodeType) => {
    setTypes([type]);
    setView("table");
  };

  return (
    <div className="h-full flex flex-col">
      <div className="flex items-center gap-3.5 px-8 pt-[22px]">
        <h1 className="text-[22px] font-semibold tracking-[-0.01em]">전체 기간</h1>
        {data && data.nodes.length > 0 && (
          <>
            <span className="text-[14px] text-fg-3 tabular-nums">
              {data.summary.first_date && `${fullDate(data.summary.first_date)}부터 오늘까지 · `}
              일정 {data.summary.events}건 · 별점 {data.summary.rated}건
            </span>
            <div className="ml-auto">
              <Segmented ariaLabel="보기 방식" options={VIEWS} value={view} onChange={setView} cellWidth={72} cellHeight={32} />
            </div>
          </>
        )}
      </div>

      {isError && !data ? (
        <div className="mx-8 mt-[22px] py-12 border-t border-line">
          <p className="text-[15px] leading-[1.7] text-fg-3">그래프를 불러오지 못했습니다.</p>
          <Button variant="ghost" onClick={() => refetch()} className="mt-4 h-9 px-3.5">
            다시 불러오기
          </Button>
        </div>
      ) : !data ? null : data.nodes.length === 0 ? (
        <div className="mx-8 mt-[22px] py-12 border-t border-line">
          <p className="text-[15px] font-semibold">아직 그래프가 비어 있습니다.</p>
          <p className="mt-1.5 text-[15px] leading-[1.7] text-fg-3">일정을 기록하고 별점을 남기면 사람·장소·시간대가 이어집니다.</p>
          <Button variant="primary" onClick={() => router.push("/calendar")} className="mt-4 h-[38px] px-4">
            Calendar로 가기
          </Button>
        </div>
      ) : (
        <>
          <div className="flex items-center gap-2 px-8 pt-4">
            {LANES.map((lane) => {
              const on = types.includes(lane.type);
              return (
                <button
                  key={lane.type}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggleType(lane.type)}
                  className={`flex items-center gap-2 h-8 px-3 rounded-[7px] border text-[13px] font-medium transition-colors duration-150 ${
                    on ? "bg-accent-tint border-accent-line text-fg" : "border-line text-fg-3"
                  }`}
                >
                  <span aria-hidden="true" className={`size-3 rounded-[3px] border-[1.5px] ${on ? "bg-accent border-accent" : "border-fg-4"}`} />
                  {lane.label}
                  <span className="text-fg-4 tabular-nums">{count(lane.type)}</span>
                </button>
              );
            })}
            {q && (
              <>
                <span role="status" className="ml-3 text-[13px] text-fg-2 tabular-nums">‘{q}’ 검색 결과 {visibleNodes.length}건</span>
                <Link href="/graph" className="text-[13px] text-accent-ink underline underline-offset-[3px]">
                  검색 지우기
                </Link>
              </>
            )}
          </div>

          <div className={`flex-1 min-h-0 grid grid-cols-[minmax(0,1fr)_340px] mt-4 border-t border-line transition-opacity duration-200 ${isFetching ? "opacity-60" : ""}`}>
            <div className="min-h-0 overflow-auto px-8 py-6">
              {view === "graph" ? (
                <GraphLanes nodes={data.nodes} links={data.links} types={types} selectedId={selectedId} onSelect={select} onShowMore={showMore} />
              ) : (
                <GraphTable nodes={visibleNodes} selectedId={selectedId} onSelect={select} />
              )}
            </div>
            <aside className="min-h-0 overflow-y-auto border-l border-line px-7 py-6">
              <GraphDetail node={selected} byId={byId} links={data.links} onSelect={setSelectedId} />
            </aside>
          </div>
        </>
      )}
    </div>
  );
}
