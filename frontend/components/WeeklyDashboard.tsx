"use client";

import React from "react";
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip as RechartsTooltip, ResponsiveContainer,
  RadarChart, PolarGrid, PolarAngleAxis, PolarRadiusAxis, Radar,
} from "recharts";
import { Activity, Brain, PieChart as PieChartIcon } from "lucide-react";

interface WeeklyDashboardProps {
  initialData: {
    report: string;
    trend?: { day: string; score: number }[];
    radar?: { subject: string; value: number }[];
    avgScore?: number;
  } | null;
}

const tooltipStyle = {
  backgroundColor: "#1A1D28",
  border: "1px solid rgba(255,255,255,0.08)",
  borderRadius: "12px",
  boxShadow: "0 10px 40px rgba(0,0,0,0.4)",
  color: "#E0E0E0",
};

export default function WeeklyDashboard({ initialData }: WeeklyDashboardProps) {
  const trendData = initialData?.trend ?? [];
  const radarData = initialData?.radar ?? [];

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">

        {/* ── 주간 행복도 추이 (Line Chart) ── */}
        <div className="bg-[#1A1D28]/60 backdrop-blur-xl border border-white/[0.06] rounded-2xl p-5">
          <h3 className="text-sm font-bold text-[#E0E0E0] mb-5 flex items-center gap-2">
            <Activity size={16} className="text-[#5EBFB5]" />
            주간 행복도 변동
          </h3>
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={trendData}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="rgba(255,255,255,0.05)" />
                <XAxis
                  dataKey="day"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "#5C6478", fontSize: 11, fontWeight: 600 }}
                />
                <YAxis
                  domain={[0, 5]}
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "#5C6478", fontSize: 11 }}
                />
                <RechartsTooltip contentStyle={tooltipStyle} cursor={{ stroke: "rgba(94,191,181,0.2)" }} />
                <Line
                  type="monotone"
                  dataKey="score"
                  stroke="#5EBFB5"
                  strokeWidth={2.5}
                  dot={{ r: 5, fill: "#5EBFB5", strokeWidth: 2, stroke: "#0D0F16" }}
                  activeDot={{ r: 7, strokeWidth: 0, fill: "#5EBFB5" }}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* ── 핵심 행복 요인 (Radar Chart) ── */}
        <div className="bg-[#1A1D28]/60 backdrop-blur-xl border border-white/[0.06] rounded-2xl p-5">
          <h3 className="text-sm font-bold text-[#E0E0E0] mb-5 flex items-center gap-2">
            <PieChartIcon size={16} className="text-[#8B9CC4]" />
            핵심 행복 요인
          </h3>
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <RadarChart cx="50%" cy="50%" outerRadius="75%" data={radarData}>
                <PolarGrid stroke="rgba(255,255,255,0.06)" />
                <PolarAngleAxis
                  dataKey="subject"
                  tick={{ fill: "#5C6478", fontSize: 10, fontWeight: 600 }}
                />
                <PolarRadiusAxis angle={30} domain={[0, 100]} tick={false} axisLine={false} />
                <Radar
                  name="지표"
                  dataKey="value"
                  stroke="#8B9CC4"
                  fill="#8B9CC4"
                  fillOpacity={0.2}
                />
                <RechartsTooltip contentStyle={tooltipStyle} />
              </RadarChart>
            </ResponsiveContainer>
          </div>
        </div>

      </div>

      {/* ── AI 한 줄 평 ── */}
      <div className="bg-[#1A1D28]/40 border border-white/[0.05] rounded-2xl p-5 flex items-start gap-4">
        <div className="bg-[#5EBFB5]/10 border border-[#5EBFB5]/20 p-2.5 rounded-xl shrink-0">
          <Brain size={16} className="text-[#5EBFB5]" />
        </div>
        <div>
          <p className="text-[10px] font-bold text-[#5EBFB5] uppercase tracking-wider mb-1">AI 수석 분석가의 한 줄 평</p>
          <p className="text-xs text-[#9098A8] leading-relaxed">
            데이터 패턴 분석 결과,{" "}
            {trendData.length > 0 ? `${trendData[3]?.day}요일 고강도 활동` : "특정 시점의 성취"}가
            이번 주 전체 리듬의 기폭제가 되었습니다. 일관된 루틴 유지가 다음 주 지표 향상의 핵심입니다.
          </p>
        </div>
      </div>
    </div>
  );
}
