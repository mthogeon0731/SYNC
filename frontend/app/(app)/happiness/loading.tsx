export default function Loading() {
  return (
    <div className="animate-pulse space-y-4 px-5 py-5 max-w-4xl mx-auto">
      <div className="h-6 w-48 bg-white/[0.05] rounded-lg" />
      <div className="h-4 w-64 bg-white/[0.04] rounded-md" />
      <div className="bg-[#1A1D28]/60 rounded-2xl border border-white/[0.06] h-[480px] mt-6" />
    </div>
  );
}
