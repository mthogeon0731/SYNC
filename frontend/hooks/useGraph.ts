// 지식 그래프 조회 훅 — GET /api/graph (로그인한 본인 그래프만, react-query 캐시)
import { useQuery } from "@tanstack/react-query";
import { authFetch, API_BASE } from "@/lib/authFetch";
import type { GraphData } from "@/types/graph";

const fetchGraph = async (): Promise<GraphData> => {
  const res = await authFetch(`${API_BASE}/api/graph`);
  if (!res.ok) throw new Error("그래프 조회 실패");
  return res.json();
};

export function useGraph() {
  return useQuery({ queryKey: ["knowledge-graph"], queryFn: fetchGraph });
}
