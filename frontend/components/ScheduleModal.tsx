"use client";

import { useCallback, useMemo, useState } from "react";
import { Schedule, TransitInfoCache } from "@/types/schedule";
import NaverMap from "@/components/NaverMap";
import MobilityCard from "@/components/MobilityCard";
import { useMobility, MobilityData } from "@/hooks/useMobility";
import { authFetch } from "@/lib/authFetch";
import { Sparkles, Navigation, MapPin, ExternalLink } from "lucide-react";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

interface Props {
  schedule: Schedule;
  onClose:  () => void;
  onDelete: (id: number | string) => void;
  onUpdate: (id: number | string, data: Partial<Schedule>) => void;
}

// ── 시간 유틸 ──────────────────────────────────────────────────────
const floatToTimeParts = (f: number) => {
  const total = Math.round(f * 60);
  let h = Math.floor(total / 60) % 24;
  if (h < 0) h += 24;
  const m = total % 60;
  return { ampm: h >= 12 ? "PM" : "AM", h12: h % 12 === 0 ? 12 : h % 12, m };
};

const timePartsToFloat = (ampm: string, h12: number, m: number) => {
  let h = Number(h12);
  if (ampm === "PM" && h !== 12) h += 12;
  if (ampm === "AM" && h === 12) h = 0;
  return h + Number(m) / 60;
};

const fmt24 = (f: number) => {
  const total = Math.round(f * 60);
  let h = Math.floor(total / 60) % 24;
  if (h < 0) h += 24;
  const m = total % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
};

const HOURS_12 = Array.from({ length: 12 }, (_, i) => i + 1);
const MINUTES  = [0, 15, 30, 45] as const;
const TMAP_CODE: Record<string, number> = { drive: 0, transit: 10, walk: 30 };

// ── 공용 select 스타일 ────────────────────────────────────────────
const sel =
  "bg-transparent outline-none cursor-pointer text-[#E0E0E0] font-bold [color-scheme:dark]";

export default function ScheduleModal({ schedule, onClose, onDelete, onUpdate }: Props) {
  const [editHour,     setEditHour]     = useState(schedule.hour);
  const [editDuration, setEditDuration] = useState(schedule.duration);
  const [editWithWho,  setEditWithWho]  = useState(schedule.withWho ?? "");
  const [editMemo,     setEditMemo]     = useState(schedule.memo ?? "");
  const [editAddress,  setEditAddress]  = useState(schedule.address ?? "");
  const [mapAddress,   setMapAddress]   = useState(schedule.address || schedule.location || "");
  const [destCoords,   setDestCoords]   = useState<{ lat: number; lng: number } | null>(
    schedule.destLat && schedule.destLng
      ? { lat: schedule.destLat, lng: schedule.destLng }
      : null,
  );

  // transit_info 캐시: schedule.transitInfo를 로컬 상태로 관리
  const [localTransitInfo, setLocalTransitInfo] = useState<MobilityData | null>(
    schedule.transitInfo as MobilityData ?? null,
  );

  const handleSaveTransitCache = useCallback(async (cacheData: TransitInfoCache) => {
    setLocalTransitInfo(cacheData as MobilityData);
    try {
      await authFetch(`${API_BASE}/api/schedules/${schedule.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ transitInfo: cacheData }),
      });
      onUpdate(schedule.id, { transitInfo: cacheData });
    } catch {
      // 캐시 저장 실패는 UX에 영향 없음
    }
  }, [schedule.id, onUpdate]);

  const { data: mobilityData, loading: mobilityLoading, logChoice, gpsError } = useMobility(destCoords, {
    cachedData: localTransitInfo as TransitInfoCache ?? undefined,
    onSaveCache: handleSaveTransitCache,
  });

  const startParts = floatToTimeParts(editHour);
  const endParts   = floatToTimeParts(editHour + editDuration);

  // ── 출발 정보 역산 ───────────────────────────────────────────────
  const departureInfo = useMemo(() => {
    if (!mobilityData) return null;
    const mode = mobilityData.preferred_mode;
    const minutes =
      mode === "walk"    ? mobilityData.walking?.minutes
      : mode === "transit" ? mobilityData.transit?.minutes
      : mobilityData.driving?.minutes;
    if (!minutes) return null;

    const now     = new Date();
    const nowMin  = now.getHours() * 60 + now.getMinutes();
    const deptMin = Math.round(editHour * 60) - minutes;
    const diff    = deptMin - nowMin;

    const dH = Math.floor(((deptMin % 1440) + 1440) % 1440 / 60);
    const dM = ((deptMin % 60) + 60) % 60;
    return {
      timeStr: `${String(dH).padStart(2, "0")}:${String(dM).padStart(2, "0")}`,
      diff,
      minutes,
    };
  }, [mobilityData, editHour]);

  const updateStart = useCallback((field: "ampm" | "h12" | "m", val: string | number) => {
    const np = { ...startParts, [field]: val };
    setEditHour(timePartsToFloat(np.ampm, Number(np.h12), Number(np.m)));
  }, [startParts]);

  const updateEnd = useCallback((field: "ampm" | "h12" | "m", val: string | number) => {
    const np  = { ...endParts, [field]: val };
    const end = timePartsToFloat(np.ampm, Number(np.h12), Number(np.m));
    let   dur = end - editHour;
    if (dur === 0) dur = 0.25;
    else if (dur < 0) dur += 24;
    setEditDuration(dur);
  }, [endParts, editHour]);

  const handleSave = useCallback(() => {
    const end     = editHour + editDuration;
    const timeStr = `${fmt24(editHour)} - ${fmt24(end)}`;
    onUpdate(schedule.id, { hour: editHour, duration: editDuration, withWho: editWithWho, memo: editMemo, address: editAddress || undefined, timeStr });
    onClose();
  }, [editHour, editDuration, editWithWho, editMemo, editAddress, schedule.id, onUpdate, onClose]);

  const navigateWithTmap = useCallback((mode: string) => {
    logChoice(mode as "walk" | "transit" | "drive");
    const name = editAddress || schedule.location;
    if (!destCoords || !name) return;
    window.location.href =
      `tmap://route?goalx=${destCoords.lng}&goaly=${destCoords.lat}` +
      `&goalname=${encodeURIComponent(name)}` +
      `&reqCoordType=WGS84GEO&resCoordType=WGS84GEO&carCode=${TMAP_CODE[mode] ?? 10}`;
  }, [logChoice, destCoords, editAddress, schedule.location]);

  // ── 출발 배너 스타일 ─────────────────────────────────────────────
  const deptStyle =
    !departureInfo ? null
    : departureInfo.diff < 0
      ? { bg: "bg-red-500/10 border-red-500/30",   text: "text-red-400",   label: "이미 출발했어야 합니다",        icon: "🚨" }
      : departureInfo.diff <= 15
      ? { bg: "bg-amber-500/10 border-amber-500/30", text: "text-amber-400", label: `${departureInfo.diff}분 후 출발`, icon: "⚡" }
      : { bg: "bg-[#5EBFB5]/10 border-[#5EBFB5]/30", text: "text-[#5EBFB5]", label: `${departureInfo.diff}분 후 출발`, icon: "🕐" };

  // ── Time picker 렌더러 ───────────────────────────────────────────
  const picker = (
    label: "START" | "END",
    parts: { ampm: string; h12: number; m: number },
    onChange: (f: "ampm" | "h12" | "m", v: string | number) => void,
    accent: boolean,
  ) => (
    <div className="flex items-center gap-1.5">
      <span className={`text-[8px] font-black w-9 shrink-0 uppercase tracking-widest ${accent ? "text-[#5EBFB5]" : "text-[#5C6478]"}`}>
        {label}
      </span>
      <div className={`flex items-center gap-0.5 text-sm font-bold ${accent ? "text-[#5EBFB5]" : "text-[#9098A8]"}`}>
        <select value={parts.ampm} onChange={(e) => onChange("ampm", e.target.value)} className={sel} style={accent ? { color: "#5EBFB5" } : { color: "#9098A8" }}>
          <option value="AM">AM</option>
          <option value="PM">PM</option>
        </select>
        <select value={parts.h12} onChange={(e) => onChange("h12", e.target.value)} className={sel} style={accent ? { color: "#5EBFB5" } : { color: "#9098A8" }}>
          {HOURS_12.map((h) => <option key={h} value={h}>{String(h).padStart(2, "0")}</option>)}
        </select>
        <span className="text-[#3A3F52] mx-0.5">:</span>
        <select value={parts.m} onChange={(e) => onChange("m", e.target.value)} className={sel} style={accent ? { color: "#5EBFB5" } : { color: "#9098A8" }}>
          {MINUTES.map((m) => <option key={m} value={m}>{String(m).padStart(2, "0")}</option>)}
        </select>
      </div>
    </div>
  );

  return (
    <div
      className="fixed inset-0 bg-[#0D0F16]/80 backdrop-blur-xl z-[1000] flex items-center justify-center p-4 sm:p-6"
      onClick={onClose}
    >
      <div
        className="bg-[#12141C] border border-white/[0.08] w-[95vw] lg:w-[78vw] max-w-[1360px] rounded-2xl shadow-[0_32px_80px_rgba(0,0,0,0.6)] relative flex flex-col h-[88vh] min-h-[600px] animate-in fade-in zoom-in-95 duration-200"
        onClick={(e) => e.stopPropagation()}
      >

        {/* ── 모달 헤더 ─────────────────────────────────────────── */}
        <div className="px-8 py-5 flex items-start justify-between border-b border-white/[0.06] shrink-0">
          <div>
            <p className="text-[9px] font-bold text-[#5EBFB5] uppercase tracking-[0.2em] mb-1">
              Sync OS · Analysis
            </p>
            <div className="flex items-center gap-2.5 flex-wrap">
              <h3 className="text-xl font-bold text-white tracking-tight">{schedule.title}</h3>
              {schedule.category && (
                <span className="text-[9px] font-black text-[#5EBFB5] bg-[#5EBFB5]/10 border border-[#5EBFB5]/25 px-2 py-0.5 rounded-full uppercase tracking-wider">
                  #{schedule.category}
                </span>
              )}
            </div>
          </div>
          <button
            onClick={onClose}
            className="text-[#5C6478] hover:text-[#E0E0E0] transition-colors p-1.5 rounded-lg hover:bg-white/[0.05] text-lg mt-0.5"
          >
            ✕
          </button>
        </div>

        {/* ── 본문 2열 ──────────────────────────────────────────── */}
        <div className="flex-1 overflow-hidden grid grid-cols-1 md:grid-cols-2 gap-0 min-h-0">

          {/* ══ 왼쪽: WHEN / WITH / AI INSIGHT ══════════════════ */}
          <div className="flex flex-col gap-4 p-6 border-r border-white/[0.06] overflow-hidden">

            {/* WHEN + WITH 나란히 */}
            <div className="grid grid-cols-2 gap-3 shrink-0">
              {/* WHEN */}
              <div className="bg-[#1A1D28]/60 border border-white/[0.07] rounded-2xl p-4 flex flex-col gap-2.5">
                <p className="text-[9px] font-bold text-[#9098A8] uppercase tracking-[0.18em]">When</p>
                <div className="space-y-1.5">
                  {picker("START", startParts, updateStart, true)}
                  {picker("END",   endParts,   updateEnd,   false)}
                </div>
              </div>

              {/* WITH */}
              <div className="bg-[#1A1D28]/60 border border-white/[0.07] rounded-2xl p-4 flex flex-col gap-2.5 focus-within:border-[#5EBFB5]/30 transition-colors">
                <p className="text-[9px] font-bold text-[#9098A8] uppercase tracking-[0.18em]">With</p>
                <input
                  type="text"
                  value={editWithWho}
                  onChange={(e) => setEditWithWho(e.target.value)}
                  placeholder="미정"
                  className="bg-transparent text-[#E0E0E0] font-semibold text-sm outline-none placeholder:text-[#3A3F52] w-full"
                />
              </div>
            </div>

            {/* AI INSIGHT — 핵심 영역 */}
            <div className="flex-1 min-h-0 relative rounded-2xl overflow-hidden border border-[#5EBFB5]/20 bg-[#5EBFB5]/[0.04]">
              {/* 왼쪽 accent 라인 */}
              <div className="absolute top-0 left-0 w-0.5 h-full bg-gradient-to-b from-[#5EBFB5] to-[#5EBFB5]/10" />

              <div className="h-full flex flex-col px-5 py-4">
                {/* 헤더 */}
                <div className="flex items-center gap-2 mb-3 shrink-0">
                  <Sparkles size={13} className="text-[#5EBFB5]" />
                  <span className="text-[9px] font-black text-[#5EBFB5] uppercase tracking-[0.2em]">
                    AI Insight Report
                  </span>
                </div>

                {/* 인사이트 텍스트 */}
                <div className="flex-1 overflow-y-auto">
                  <p className="text-sm text-[#C8CDD8] leading-relaxed whitespace-pre-line">
                    {schedule.insight || (
                      <span className="text-[#5C6478] italic">인사이트가 없습니다.</span>
                    )}
                  </p>
                </div>
              </div>
            </div>

          </div>

          {/* ══ 오른쪽: NAVIGATION / MEMO / 버튼 ════════════════ */}
          <div className="flex flex-col gap-0 overflow-hidden">
            <div className="flex-1 overflow-y-auto p-6 flex flex-col gap-5 min-h-0">

              {/* ── NAVIGATION ────────────────────────────────────── */}
              <div className="rounded-2xl border border-white/[0.08] bg-[#1A1D28]/40 overflow-hidden shrink-0">

                {/* Navigation 헤더 */}
                <div className="px-5 py-3.5 flex items-center justify-between border-b border-white/[0.06] bg-[#1A1D28]/60">
                  <div className="flex items-center gap-2">
                    <Navigation size={13} className="text-[#5EBFB5]" />
                    <span className="text-[10px] font-bold text-[#E0E0E0] uppercase tracking-[0.15em]">
                      Navigation
                    </span>
                  </div>
                  {destCoords && (
                    <button
                      onClick={() => navigateWithTmap(mobilityData?.preferred_mode ?? "transit")}
                      className="flex items-center gap-1.5 text-[9px] font-black text-[#5EBFB5] bg-[#5EBFB5]/10 border border-[#5EBFB5]/25 px-2.5 py-1 rounded-full hover:bg-[#5EBFB5]/20 transition-colors"
                    >
                      Tmap 길찾기
                      <ExternalLink size={9} />
                    </button>
                  )}
                </div>

                <div className="p-5 space-y-4">

                  {/* 주소 입력 */}
                  <div className="flex items-center gap-2 bg-white/[0.04] border border-white/[0.07] rounded-xl px-4 py-2.5 focus-within:border-[#5EBFB5]/35 transition-colors">
                    <MapPin size={12} className="text-[#5C6478] shrink-0" />
                    <input
                      type="text"
                      value={editAddress}
                      onChange={(e) => setEditAddress(e.target.value)}
                      onBlur={() => setMapAddress(editAddress)}
                      onKeyDown={(e) => e.key === "Enter" && setMapAddress(editAddress)}
                      placeholder={schedule.location || "장소명 또는 주소 입력"}
                      className="bg-transparent text-sm text-[#E0E0E0] font-medium outline-none placeholder:text-[#3A3F52] w-full"
                    />
                  </div>

                  {/* ▌ 지도 영역 ─────────────────────────────────── */}
                  <div className="rounded-xl overflow-hidden border border-white/[0.06]">
                    <NaverMap
                      address={mapAddress || undefined}
                      locationName={schedule.location || undefined}
                      onAddressResolved={(addr) => {
                        setEditAddress(addr);
                        setMapAddress(addr);
                        onUpdate(schedule.id, { address: addr });
                      }}
                      onGeocodeSuccess={(lat, lng) => {
                        // Phase 3: 장소 좌표가 변경되면 캐시 무효화
                        const locationChanged =
                          !destCoords ||
                          destCoords.lat !== lat ||
                          destCoords.lng !== lng;
                        setDestCoords({ lat, lng });
                        onUpdate(schedule.id, { destLat: lat, destLng: lng });
                        if (locationChanged && localTransitInfo) {
                          setLocalTransitInfo(null);
                          authFetch(`${API_BASE}/api/schedules/${schedule.id}`, {
                            method: "PUT",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ transitInfo: null }),
                          }).catch(() => {});
                          onUpdate(schedule.id, { transitInfo: null });
                        }
                      }}
                      className="h-44 w-full"
                    />
                  </div>

                  {/* ── 섹션 구분선: 이동수단 ──────────────────────── */}
                  <div className="flex items-center gap-3">
                    <div className="flex-1 h-px bg-white/[0.06]" />
                    <span className="text-[9px] font-black text-[#5C6478] uppercase tracking-wider whitespace-nowrap">
                      이동 수단별 소요 시간
                    </span>
                    <div className="flex-1 h-px bg-white/[0.06]" />
                  </div>

                  {/* ▌ 이동수단 카드 ──────────────────────────────── */}
                  {gpsError ? (
                    <div className="text-center py-4 bg-white/[0.03] rounded-xl border border-white/[0.05]">
                      <p className="text-xs font-bold text-[#9098A8]">위치 권한이 필요합니다</p>
                      <p className="text-[10px] text-[#5C6478] mt-1">
                        브라우저에서 위치 접근을 허용하면 이동 시간이 표시됩니다
                      </p>
                    </div>
                  ) : (
                    <MobilityCard
                      data={mobilityData}
                      loading={mobilityLoading}
                      onSelectMode={navigateWithTmap}
                    />
                  )}

                  {/* ▌ 출발 시각 배너 ─────────────────────────────── */}
                  {deptStyle && departureInfo && (
                    <div className={`flex items-center justify-between px-4 py-3 rounded-xl border ${deptStyle.bg}`}>
                      <div>
                        <p className={`text-[10px] font-black uppercase tracking-wide ${deptStyle.text}`}>
                          {deptStyle.label}
                        </p>
                        <p className="text-[11px] text-[#9098A8] mt-0.5">
                          <span className="font-mono font-bold text-[#E0E0E0]">{departureInfo.timeStr}</span>
                          {" "}출발 →{" "}
                          <span className={`font-bold ${deptStyle.text}`}>{departureInfo.minutes}분</span> 소요
                        </p>
                      </div>
                      <span className={`text-xl ${departureInfo.diff < 0 ? "animate-pulse" : ""}`}>
                        {deptStyle.icon}
                      </span>
                    </div>
                  )}

                </div>
              </div>

              {/* ── MEMO ──────────────────────────────────────────── */}
              <div className="flex-1 min-h-[100px] bg-[#1A1D28]/40 border border-white/[0.07] rounded-2xl p-5 focus-within:border-[#5EBFB5]/25 transition-colors flex flex-col">
                <p className="text-[9px] font-bold text-[#9098A8] uppercase tracking-[0.18em] mb-2 shrink-0">
                  Personal Memo
                </p>
                <textarea
                  value={editMemo}
                  onChange={(e) => setEditMemo(e.target.value)}
                  placeholder="이 일정에 대한 생각이나 메모를 남겨보세요."
                  className="flex-1 bg-transparent text-sm text-[#C8CDD8] leading-relaxed outline-none resize-none placeholder:text-[#3A3F52]"
                />
              </div>

            </div>

            {/* ── 하단 액션 버튼 ─────────────────────────────────── */}
            <div className="shrink-0 px-6 py-4 border-t border-white/[0.06] flex gap-3">
              <button
                onClick={handleSave}
                className="flex-[3] py-3 rounded-xl font-bold text-sm bg-[#5EBFB5] text-[#0D0F16] hover:bg-[#4DAAA0] active:scale-[0.98] transition-all"
              >
                CONFIRM
              </button>
              <button
                onClick={() => onDelete(schedule.id)}
                className="flex-1 py-3 rounded-xl font-bold text-sm bg-red-500/10 border border-red-500/25 text-red-400 hover:bg-red-500/20 active:scale-[0.98] transition-all"
              >
                삭제
              </button>
            </div>

          </div>
        </div>
      </div>
    </div>
  );
}
