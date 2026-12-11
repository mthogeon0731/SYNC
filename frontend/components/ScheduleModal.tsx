"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Schedule, TransitInfoCache } from "@/types/schedule";
import NaverMap from "@/components/NaverMap";
import MobilityCard from "@/components/MobilityCard";
import Button from "@/components/ui/Button";
import { useMobility, MobilityData, TransportMode } from "@/hooks/useMobility";
import { useNowHour } from "@/hooks/useNowHour";
import { todayString } from "@/contexts/DateContext";
import { durLabel, fmtHour, MAX_LEN, plainText } from "@/lib/schedule";

interface Props {
  schedule: Schedule;
  onClose:  () => void;
  onDelete: (id: number | string) => void;
  onUpdate: (id: number | string, data: Partial<Schedule>) => void;
}

const CATEGORIES = ["업무", "학업", "식사", "운동", "데이트", "여가", "카페", "쇼핑", "문화생활", "휴식"];
// 00:00–24:00, 15분 단위
const STEPS = Array.from({ length: 97 }, (_, i) => i / 4);
const TMAP_CODE: Record<TransportMode, number> = { drive: 0, transit: 10, walk: 30 };
const MODE_LABEL: Record<TransportMode, string> = { walk: "도보", transit: "대중교통", drive: "자차" };
const MODE_KEY = { walk: "walking", transit: "transit", drive: "driving" } as const;

// 목록에 없는 값(15분 단위가 아닌 구글 가져오기 시각, 10종 밖 카테고리)도 옵션에 넣는다 — 없으면 select가 첫 옵션을 보여 준다
function withValue<T>(options: T[], value: T, sort?: (a: T, b: T) => number): T[] {
  if (options.includes(value)) return options;
  const out = [...options, value];
  return sort ? out.sort(sort) : out;
}

const fieldClass = "w-full h-10 px-3 bg-raised border border-line-strong rounded-lg text-[14px] text-fg outline-none focus:border-accent-line transition-colors duration-150";
const timeClass = "h-[38px] px-2.5 bg-raised border border-line-strong rounded-[7px] text-[14px] text-fg tabular-nums outline-none cursor-pointer";

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <div className="mb-2 text-[13px] text-fg-3">{label}</div>
      {children}
    </div>
  );
}

export default function ScheduleModal({ schedule, onClose, onDelete, onUpdate }: Props) {
  const [title,        setTitle]        = useState(schedule.title);
  const [category,     setCategory]     = useState(schedule.category ?? "");
  const [editHour,     setEditHour]     = useState(schedule.hour);
  const [editDuration, setEditDuration] = useState(schedule.duration);
  const [editWithWho,  setEditWithWho]  = useState(schedule.withWho ?? "");
  const [editMemo,     setEditMemo]     = useState(schedule.memo ?? "");
  const [editAddress,  setEditAddress]  = useState(schedule.address ?? "");
  // 주소가 없으면 비워 둬야 NaverMap이 장소명으로 지오코딩한 도로명 주소를 저장한다(장소명을 넣으면 저장 콜백이 막힘)
  const [mapAddress,   setMapAddress]   = useState(schedule.address || "");
  const [destCoords,   setDestCoords]   = useState<{ lat: number; lng: number } | null>(
    schedule.destLat && schedule.destLng ? { lat: schedule.destLat, lng: schedule.destLng } : null,
  );
  const [localTransitInfo, setLocalTransitInfo] = useState<MobilityData | null>(
    schedule.transitInfo as MobilityData ?? null,
  );
  // 삭제는 두 번 눌러야 실행 — 모달이 닫히면 이 상태도 사라져 다시 열면 처음 상태
  const [armed, setArmed] = useState(false);
  // 고른 이동 수단 — 고르기 전에는 선호 수단
  const [mode, setMode] = useState<TransportMode | null>(null);
  const nowHour = useNowHour();

  // 저장은 onUpdate(useSchedule.updateSchedule)가 PUT까지 수행 — 직접 PUT을 따로 보내면 같은 요청이 2번 나감
  const handleSaveTransitCache = useCallback((cacheData: TransitInfoCache) => {
    setLocalTransitInfo(cacheData as MobilityData);
    onUpdate(schedule.id, { transitInfo: cacheData });
  }, [schedule.id, onUpdate]);

  const { data: mobilityData, loading: mobilityLoading, logChoice, gpsError, retry } = useMobility(destCoords, {
    cachedData: localTransitInfo as TransitInfoCache ?? undefined,
    onSaveCache: handleSaveTransitCache,
  });

  // Esc — 저장하지 않고 닫는다(닫기·취소·바깥 누르기와 같다)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const editEnd = editHour + editDuration;
  const startOptions = withValue(STEPS.filter((h) => h < 24), editHour, (a, b) => a - b);
  const endOptions = withValue(STEPS.filter((h) => h > editHour), editEnd, (a, b) => a - b);

  const handleSave = useCallback(() => {
    const timeStr = `${fmtHour(editHour)} - ${fmtHour(editHour + editDuration)}`;
    const changes: Partial<Schedule> = { hour: editHour, duration: editDuration, address: editAddress || undefined, timeStr };
    // 제목·카테고리·동행인·메모는 바뀐 경우에만 전송 — 백엔드가 동행인·메모 수정 시 인물 기억을 재증류하므로 불필요한 AI 호출 방지
    if (title.trim() && title.trim() !== schedule.title) changes.title = title.trim();
    if (category !== (schedule.category ?? "")) changes.category = category;
    if (editWithWho !== (schedule.withWho ?? "")) changes.withWho = editWithWho;
    if (editMemo !== (schedule.memo ?? "")) changes.memo = editMemo;
    onUpdate(schedule.id, changes);
    onClose();
  }, [title, category, editHour, editDuration, editWithWho, editMemo, editAddress, schedule, onUpdate, onClose]);

  const navigateWithTmap = useCallback((m: TransportMode) => {
    logChoice(m);
    const name = editAddress || schedule.location;
    if (!destCoords || !name) return;
    window.location.href =
      `tmap://route?goalx=${destCoords.lng}&goaly=${destCoords.lat}` +
      `&goalname=${encodeURIComponent(name)}` +
      `&reqCoordType=WGS84GEO&resCoordType=WGS84GEO&carCode=${TMAP_CODE[m]}`;
  }, [logChoice, destCoords, editAddress, schedule.location]);

  // 이동 수단 — 고른 것, 없으면 선호, 그것도 없으면 자차(경로가 있는 수단 중에서)
  const routes = (["walk", "transit", "drive"] as const).filter((m) => mobilityData?.[MODE_KEY[m]]);
  const preferred = mobilityData?.preferred_mode ?? null;
  const chosen: TransportMode | null =
    (mode && routes.includes(mode) ? mode : null)
    ?? (preferred && routes.includes(preferred) ? preferred : null)
    ?? (routes.includes("drive") ? "drive" : routes[0] ?? null);
  const chosenMinutes = chosen ? mobilityData?.[MODE_KEY[chosen]]?.minutes : undefined;

  // 출발 안내 — 오늘 일정이고 아직 시작 전일 때만(지난 일정에 '출발 시간이 N분 지났습니다'가 뜨지 않게)
  const isToday = !schedule.date || schedule.date === todayString();
  const startMin = Math.round(editHour * 60);
  const nowMin = Math.round(nowHour * 60);
  const depart = isToday && chosen && chosenMinutes && startMin > nowMin
    ? { at: startMin - chosenMinutes, left: startMin - chosenMinutes - nowMin, minutes: chosenMinutes }
    : null;
  const departLine = depart && chosen
    ? (() => {
        const live = `실시간 ${MODE_LABEL[chosen]} ${depart.minutes}분`;
        if (depart.left > 15) return { bg: "bg-accent-tint", text: `${fmtHour(depart.at / 60)}에 출발하면 됩니다. ${live}` };
        if (depart.left >= 0) return { bg: "bg-warn-tint", text: `${fmtHour(depart.at / 60)}에 출발하세요. ${live}` };
        return { bg: "bg-danger-tint", text: `출발 시간이 ${-depart.left}분 지났습니다. ${live}` };
      })()
    : null;

  const online = (schedule.location ?? "").includes("화상") || /\(화상\)/.test(schedule.title);
  const hasPlace = !!(editAddress || schedule.location);
  const insight = plainText(schedule.insight ?? "");

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-scrim" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={schedule.title}
        onClick={(e) => e.stopPropagation()}
        className="w-[1040px] max-w-[calc(100%-64px)] h-[720px] max-h-[calc(100%-64px)] flex flex-col bg-bg border border-line-strong rounded-xl shadow-pop overflow-hidden transition-[opacity,translate] duration-160 starting:opacity-0 starting:translate-y-2"
      >
        <div className="flex-none flex items-center gap-3 pl-7 pr-6 pt-[18px] pb-4 border-b border-line">
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            maxLength={MAX_LEN.title}
            aria-label="제목"
            className="flex-1 min-w-0 h-10 px-2 -ml-2 bg-transparent border border-transparent rounded-md text-[21px] font-semibold tracking-[-0.01em] text-fg outline-none focus:border-line-strong"
          />
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            aria-label="카테고리"
            className="h-[34px] px-2.5 bg-raised border border-line-strong rounded-[7px] text-[13px] text-fg outline-none cursor-pointer"
          >
            {withValue(CATEGORIES, category).map((c) => <option key={c} value={c}>{c || "카테고리 없음"}</option>)}
          </select>
          <button type="button" onClick={onClose} className="h-[34px] px-2.5 text-[13px] text-fg-3 hover:text-fg transition-colors duration-150">
            닫기
          </button>
        </div>

        <div className="flex-1 min-h-0 grid grid-cols-2 grid-rows-1">
          <section className="min-h-0 overflow-y-auto px-7 py-[22px] border-r border-line flex flex-col gap-5">
            <Field label="시간">
              <div className="flex items-center gap-2">
                {/* 시작을 바꾸면 길이를 유지한 채 종료가 따라간다 */}
                <select value={editHour} onChange={(e) => setEditHour(Number(e.target.value))} aria-label="시작 시각" className={timeClass}>
                  {startOptions.map((h) => <option key={h} value={h}>{fmtHour(h)}</option>)}
                </select>
                <span className="text-fg-4">→</span>
                <select
                  value={editEnd}
                  onChange={(e) => setEditDuration(Math.max(0.25, Number(e.target.value) - editHour))}
                  aria-label="종료 시각"
                  className={timeClass}
                >
                  {endOptions.map((h) => <option key={h} value={h}>{fmtHour(h)}</option>)}
                </select>
                <span className="text-[13px] text-fg-4">{durLabel(editDuration)}</span>
              </div>
            </Field>
            <Field label="함께하는 사람">
              <input value={editWithWho} onChange={(e) => setEditWithWho(e.target.value)} maxLength={MAX_LEN.withWho} placeholder="미정" aria-label="함께하는 사람" className={fieldClass} />
            </Field>
            <Field label="메모">
              <textarea
                value={editMemo}
                onChange={(e) => setEditMemo(e.target.value)}
                maxLength={MAX_LEN.memo}
                placeholder="이 일정에 대한 생각을 남겨 두세요."
                aria-label="메모"
                className="w-full h-24 px-3 py-2.5 bg-raised border border-line-strong rounded-lg text-[14px] leading-[1.6] text-fg outline-none resize-none focus:border-accent-line transition-colors duration-150"
              />
            </Field>
            {insight && (
              <Field label="지난 기록에서 찾은 것">
                <p className="text-[15px] leading-[1.75] text-fg-2 text-pretty">{insight}</p>
              </Field>
            )}
          </section>

          <section className="min-h-0 overflow-y-auto px-7 py-[22px] flex flex-col gap-4">
            <Field label="장소">
              <input
                value={editAddress}
                onChange={(e) => setEditAddress(e.target.value)}
                maxLength={MAX_LEN.address}
                // 칸을 벗어나거나 Enter를 누르면 지도를 다시 찾는다
                onBlur={() => setMapAddress(editAddress)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) setMapAddress(editAddress); }}
                placeholder={schedule.location || "장소나 주소"}
                aria-label="장소"
                className={fieldClass}
              />
            </Field>

            {!online && hasPlace && (
              <div className="h-[170px] rounded-lg border border-line overflow-hidden">
                <NaverMap
                  address={mapAddress || undefined}
                  locationName={schedule.location || undefined}
                  onAddressResolved={(addr) => {
                    setEditAddress(addr);
                    setMapAddress(addr);
                    onUpdate(schedule.id, { address: addr });
                  }}
                  onGeocodeSuccess={(lat, lng) => {
                    // 좌표가 그대로면 저장할 것이 없음 — 모달을 열 때마다 같은 PUT이 나가던 문제
                    if (destCoords && destCoords.lat === lat && destCoords.lng === lng) return;
                    setDestCoords({ lat, lng });
                    // 장소가 바뀌었으면 이전 장소 기준 이동시간 캐시도 같은 PUT에서 비움(onUpdate가 PUT 수행)
                    if (localTransitInfo) setLocalTransitInfo(null);
                    onUpdate(schedule.id, { destLat: lat, destLng: lng, ...(localTransitInfo ? { transitInfo: null } : {}) });
                  }}
                  className="h-full w-full"
                />
              </div>
            )}

            {online ? (
              <p className="text-[13px] leading-[1.6] text-fg-3">화상 일정이라 이동 시간이 없습니다.</p>
            ) : !hasPlace ? (
              <p className="text-[13px] leading-[1.6] text-fg-3">장소가 없어 이동 시간을 계산하지 않았습니다.</p>
            ) : gpsError ? (
              <div className="flex items-center justify-between gap-3">
                <p className="text-[13px] leading-[1.6] text-fg-3">위치 권한이 있어야 이동 시간을 계산할 수 있습니다.</p>
                <Button variant="ghost" onClick={retry} className="flex-none h-8 px-3 text-[13px]">
                  권한 허용
                </Button>
              </div>
            ) : (
              <>
                <MobilityCard
                  data={mobilityData}
                  loading={mobilityLoading}
                  chosen={chosen}
                  onSelect={(m) => { setMode(m); navigateWithTmap(m); }}
                />
                {departLine && chosen && (
                  <div className={`flex items-center justify-between gap-3 px-3.5 py-3 rounded-lg border border-line ${departLine.bg}`}>
                    <span className="text-[14px] text-fg tabular-nums">{departLine.text}</span>
                    <Button variant="ghost" onClick={() => navigateWithTmap(chosen)} className="flex-none h-8 px-3 text-[13px]">
                      Tmap으로 길찾기
                    </Button>
                  </div>
                )}
              </>
            )}
          </section>
        </div>

        <div className="flex-none flex items-center gap-2 pl-7 pr-6 py-3.5 border-t border-line">
          <Button
            variant={armed ? "danger-armed" : "danger"}
            onClick={() => (armed ? onDelete(schedule.id) : setArmed(true))}
            className="h-[38px] px-3.5"
          >
            {armed ? "한 번 더 누르면 삭제됩니다" : "삭제"}
          </Button>
          <Button variant="ghost" onClick={onClose} className="ml-auto h-[38px] px-4">
            취소
          </Button>
          <Button variant="primary" onClick={handleSave} className="h-[38px] px-[22px]">
            저장
          </Button>
        </div>
      </div>
    </div>
  );
}
