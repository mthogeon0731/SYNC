import ResequenceBoard from "@/components/resequence/ResequenceBoard";
import DateRow from "@/components/DateRow";

export default async function ResequencePage({
  searchParams,
}: {
  searchParams: Promise<{ date?: string }>;
}) {
  const params = await searchParams;

  // 기본 날짜·라벨은 보드가 DateContext(로컬 오늘)로 처리 — 서버 UTC 계산은 KST 오전에 전날이 됨
  return (
    <div className="h-full flex flex-col overflow-hidden">
      <DateRow summary="왼쪽 일정을 오른쪽으로 끌어 이상적인 순서를 만드세요" />
      <div className="flex-1 min-h-0 px-8 pt-[18px]">
        <ResequenceBoard date={params.date} />
      </div>
    </div>
  );
}
