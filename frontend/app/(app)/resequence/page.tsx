import ResequenceBoard from "@/components/resequence/ResequenceBoard";

export default async function ResequencePage({
  searchParams,
}: {
  searchParams: Promise<{ date?: string }>;
}) {
  const params = await searchParams;
  const targetDate = params.date ?? new Date().toISOString().split("T")[0];

  return (
    <div className="flex flex-col h-full px-5 pb-5 pt-4 gap-4 overflow-hidden">
      <div className="shrink-0 flex items-center gap-3">
        <div className="w-1.5 h-1.5 rounded-full bg-[#5EBFB5]" />
        <span className="text-[10px] font-bold text-[#9098A8] uppercase tracking-[0.2em]">
          Reflection · {targetDate}
        </span>
      </div>
      <div className="flex-1 min-h-0">
        <ResequenceBoard date={targetDate} />
      </div>
    </div>
  );
}
