"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Sparkles, PlayCircle, Loader2, Brain } from "lucide-react";
import WeeklyDashboard from "@/components/WeeklyDashboard";
import { authFetch } from "@/lib/authFetch";

const fetchReport = async () => {
  const res = await authFetch("http://localhost:8000/api/reports/happiness");
  if (!res.ok) return null;
  return res.json();
};

const generateReport = async () => {
  const res = await authFetch("http://localhost:8000/api/reports/happiness", { method: "POST" });
  if (!res.ok) throw new Error("보고서 생성 실패");
  return res.json();
};

const Skeleton = () => (
  <div className="animate-pulse space-y-4">
    <div className="h-6 w-48 bg-white/[0.05] rounded-lg" />
    <div className="h-4 w-64 bg-white/[0.04] rounded-md" />
    <div className="bg-[#1A1D28]/60 rounded-2xl border border-white/[0.06] h-[480px] mt-6" />
  </div>
);

export default function HappinessPage() {
  const queryClient = useQueryClient();

  const { data, isLoading, isFetching } = useQuery({
    queryKey: ["happiness-report"],
    queryFn:  fetchReport,
  });

  const mutation = useMutation({
    mutationFn: generateReport,
    onSuccess:  (newData) => queryClient.setQueryData(["happiness-report"], newData),
  });

  return (
    <div className="flex-1 h-full overflow-y-auto px-5 py-5">
      <div className="max-w-4xl mx-auto">
        {isLoading ? (
          <Skeleton />
        ) : !data ? (
          <div className="flex flex-col items-center justify-center py-24 bg-[#1A1D28]/60 backdrop-blur-xl border border-white/[0.06] rounded-2xl">
            <div className="bg-[#5EBFB5]/10 border border-[#5EBFB5]/20 p-5 rounded-2xl mb-6">
              <Sparkles size={36} className="text-[#5EBFB5]" />
            </div>
            <h2 className="text-xl font-bold text-[#E0E0E0] mb-2">Weekly Insight 준비 완료</h2>
            <p className="text-[#9098A8] text-sm text-center mb-8 max-w-sm">분석 버튼을 누르면 일주일을 데이터로 해독합니다.</p>
            <button
              onClick={() => mutation.mutate()}
              disabled={mutation.isPending}
              className="flex items-center gap-2 bg-[#5EBFB5]/15 border border-[#5EBFB5]/35 text-[#5EBFB5] px-8 py-3.5 rounded-xl font-bold text-sm hover:bg-[#5EBFB5]/25 transition-colors disabled:opacity-50"
            >
              {mutation.isPending ? <Loader2 className="animate-spin" size={18} /> : <><PlayCircle size={18} /> 분석 시작 ✦</>}
            </button>
          </div>
        ) : (
          <div className="space-y-5">
            <div className="flex items-end justify-between">
              <div>
                <p className="text-[9px] font-bold text-[#5EBFB5] uppercase tracking-[0.2em] mb-1">Ghost Distillation Report</p>
                <h1 className="text-xl font-bold text-[#E0E0E0]">Weekly Happiness Report</h1>
                <p className="text-xs text-[#5C6478] mt-0.5">{isFetching ? "최신 데이터 동기화 중..." : "5분간 유지되는 스마트 캐시 분석"}</p>
              </div>
              <button
                onClick={() => mutation.mutate()}
                disabled={mutation.isPending}
                className="flex items-center gap-2 bg-[#1A1D28]/60 border border-white/[0.08] text-[#9098A8] px-5 py-2.5 rounded-xl text-xs font-bold hover:border-[#5EBFB5]/30 hover:text-[#5EBFB5] transition-colors disabled:opacity-50"
              >
                {mutation.isPending ? <Loader2 className="animate-spin" size={14} /> : <><PlayCircle size={14} /> 재분석</>}
              </button>
            </div>
            <div className="bg-[#1A1D28]/60 backdrop-blur-xl border border-white/[0.06] rounded-2xl p-6">
              <div className="flex items-center gap-2 mb-4">
                <Brain size={14} className="text-[#5EBFB5]" />
                <span className="text-[9px] font-bold text-[#5EBFB5] uppercase tracking-wider">AI Report</span>
              </div>
              <div className="border-l-2 border-[#5EBFB5]/40 pl-5">
                <p className="whitespace-pre-wrap leading-relaxed text-[#9098A8] text-sm">{data.report}</p>
              </div>
            </div>
            <WeeklyDashboard initialData={data} />
          </div>
        )}
      </div>
    </div>
  );
}
