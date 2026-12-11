// 겹치는 일정 열 배정 — 시작 순으로 훑어 겹치는 묶음을 만들고, 묶음 안에서는 왼쪽부터 빈 열에 넣는다. import가 없어 node --test로 바로 검사한다

export interface Span {
  start: number; // 시 (14.5 = 14:30)
  end: number;
}

export function assignColumns<T extends Span>(items: T[]): (T & { col: number; cols: number })[] {
  const sorted = [...items].sort((a, b) => a.start - b.start || b.end - a.end);
  const out: (T & { col: number; cols: number })[] = [];
  let cluster: T[] = [];
  let clusterEnd = -Infinity;

  const flush = () => {
    const colEnds: number[] = [];
    const placed = cluster.map((it) => {
      // 1e-6: 앞 일정이 끝나는 시각에 바로 시작하는 일정은 같은 열에 둔다(부동소수 오차 허용)
      let col = colEnds.findIndex((end) => end <= it.start + 1e-6);
      if (col < 0) {
        col = colEnds.length;
        colEnds.push(it.end);
      } else {
        colEnds[col] = it.end;
      }
      return { it, col };
    });
    for (const { it, col } of placed) out.push({ ...it, col, cols: colEnds.length });
    cluster = [];
  };

  for (const it of sorted) {
    if (cluster.length && it.start >= clusterEnd - 1e-6) {
      flush();
      clusterEnd = -Infinity;
    }
    cluster.push(it);
    clusterEnd = Math.max(clusterEnd, it.end);
  }
  if (cluster.length) flush();
  return out;
}
