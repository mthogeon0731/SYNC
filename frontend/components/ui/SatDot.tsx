// 만족도 점 — 평균 별점을 시안의 4가지 표시(높음 채움·보통 테두리·낮음 채움·별점 없음 점선)로 그린다
import { satColor } from "@/lib/schedule";

export default function SatDot({ avg, size = 10 }: { avg: number | null; size?: number }) {
  const mid = avg != null && avg > 2.5 && avg < 3.5;
  return (
    <span
      aria-hidden="true"
      className="flex-none rounded-full border-[1.5px]"
      style={{
        width: size,
        height: size,
        background: avg == null ? "transparent" : mid ? "var(--bg-active)" : satColor(avg),
        borderColor: avg == null ? "var(--fg-4)" : satColor(avg),
        borderStyle: avg == null ? "dashed" : "solid",
      }}
    />
  );
}
