// Graph 탭 API(GET /api/graph) 응답 — 지식 그래프의 개체 노드·연결과 만족도 통계(건수·평균은 백엔드가 센 값)
export type GraphNodeType = "timeslot" | "category" | "person" | "place";

export interface GraphStats {
  events: number;            // 함께 기록된 일정 수
  rated: number;             // 그중 별점이 있는 일정 수
  avg_rating: number | null; // 평균 별점 (별점이 없으면 null)
  last_date: string | null;  // 마지막 일정 날짜 (YYYY-MM-DD)
}

export interface GraphNode extends GraphStats {
  id: number;
  type: GraphNodeType;
  key: string;
  label: string;
}

// 같은 일정에 함께 기록된, 유형이 다른 두 개체
export interface GraphLink extends GraphStats {
  source: number;
  target: number;
}

export interface GraphData {
  // 첫 기록부터 지금까지 전체. first_date/last_date는 투영된 일정의 가장 이른·늦은 날짜(YYYY-MM-DD)
  summary: { events: number; rated: number; first_date: string | null; last_date: string | null };
  nodes: GraphNode[];
  links: GraphLink[];
}
