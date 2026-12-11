"use client";
// Settings 탭 — Google Calendar 연동·가져오기, 알림(브라우저 알림·미팅 준비 브리핑 시점·회복 휴식 자동 추가), 화면 테마, 계정(로그아웃·계정 삭제)

import { useEffect, useState, type ReactNode } from "react";
import { useSearchParams } from "next/navigation";
import { useTheme } from "next-themes";
import Button from "@/components/ui/Button";
import Segmented from "@/components/ui/Segmented";
import Toggle from "@/components/ui/Toggle";
import { useAuth } from "@/contexts/AuthContext";
import { useUserSettings, type UserSettings } from "@/hooks/useUserSettings";
import { authFetch, API_BASE } from "@/lib/authFetch";
import { pushState, subscribePush, unsubscribePush, type PushState } from "@/lib/push";
import { supabase } from "@/lib/supabaseClient";

interface SyncResult {
  imported: number;
  skipped_duplicate: number;
  skipped_allday: number;
  errors: number;
}

const RANGES = [7, 30, 90] as const;
const RANGE_OPTIONS = RANGES.map((d) => ({ value: String(d), label: `${d}일` }));
const THEMES = [{ value: "dark", label: "다크" }, { value: "light", label: "라이트" }] as const;
const LEADS: UserSettings["briefing_lead_min"][] = [10, 15, 30];

// OAuth 콜백이 붙여 주는 ?google= 결과 → 상태 줄 아래 한 줄
const OAUTH_MSG: Record<string, { text: string; tone: string }> = {
  connected: { text: "Google Calendar 연동을 마쳤습니다.", tone: "text-accent-ink" },
  denied:    { text: "연동을 취소했습니다.", tone: "text-fg-3" },
  error:     { text: "연동 중 오류가 발생했습니다. 다시 시도해 주세요.", tone: "text-danger" },
};

function Section({ title, desc, last, children }: { title: string; desc?: string; last?: boolean; children: ReactNode }) {
  return (
    <section className={`grid grid-cols-[220px_minmax(0,1fr)] gap-8 py-7 ${last ? "" : "border-b border-line"}`}>
      <div>
        <h2 className="text-[15px] font-semibold">{title}</h2>
        {desc && <p className="mt-1.5 text-[13px] leading-[1.6] text-fg-3">{desc}</p>}
      </div>
      <div className="min-w-0">{children}</div>
    </section>
  );
}

// 안내 줄(note)은 행 아래에 둔다 — 행 안에 두면 스위치가 제목이 아니라 안내 줄까지의 가운데로 내려간다
function Row({ title, desc, children, className = "", note }: { title: string; desc: string; children: ReactNode; className?: string; note?: ReactNode }) {
  return (
    <div className={className}>
      <div className="flex items-center justify-between gap-5">
        <div>
          <div className="text-[14px] text-fg">{title}</div>
          <div className="mt-[3px] text-[13px] text-fg-3">{desc}</div>
        </div>
        {children}
      </div>
      {note}
    </div>
  );
}

// ── Google Calendar ──────────────────────────────────────────────
function GoogleCalendar() {
  const searchParams = useSearchParams();
  const [connected, setConnected] = useState<boolean | null>(null);
  const [oauth, setOauth] = useState<string | null>(null);
  const [connectError, setConnectError] = useState<string | null>(null);
  const [days, setDays] = useState<(typeof RANGES)[number]>(30);
  const [importing, setImporting] = useState(false);
  const [result, setResult] = useState<SyncResult | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const [unlinkArmed, setUnlinkArmed] = useState(false);
  const [unlinkError, setUnlinkError] = useState(false);

  // Google OAuth 콜백 결과 처리
  useEffect(() => {
    const google = searchParams.get("google");
    if (google && OAUTH_MSG[google]) setOauth(google);
    if (google === "connected") setConnected(true);
    // 결과를 읽은 뒤 쿼리를 지워, 연동 해제·새로고침 후에도 '연동 완료' 줄이 다시 뜨지 않게 함
    if (google) window.history.replaceState(null, "", window.location.pathname);
  }, [searchParams]);

  // 연동 상태 초기 조회
  useEffect(() => {
    authFetch(`${API_BASE}/api/calendar/status`)
      .then((r) => r.json())
      .then((d) => setConnected(d.connected ?? false))
      .catch(() => setConnected(false));
  }, []);

  const connect = async () => {
    setConnectError(null);
    try {
      const res = await authFetch(`${API_BASE}/api/calendar/auth-url`);
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.url) {
        // 같은 탭에서 이동해야 콜백 리다이렉트(/settings?google=...)가 이 화면의 쿼리 처리로 돌아온다(팝업이면 결과가 팝업 안에만 남음)
        window.location.assign(data.url);
      } else {
        // 503 = 서버에 Google 클라이언트 키가 비어 있음
        setConnectError(res.status === 503 ? "Google 연동 설정이 비어 있습니다. 관리자에게 문의해 주세요." : "연동을 시작하지 못했습니다. 다시 시도해 주세요.");
      }
    } catch {
      setConnectError("연동을 시작하지 못했습니다. 다시 시도해 주세요.");
    }
  };

  const doImport = async () => {
    setImporting(true);
    setImportError(null);
    try {
      const res = await authFetch(`${API_BASE}/api/calendar/sync?days=${days}`, { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "");
      setResult(data);
    } catch (e) {
      setResult(null);
      setImportError((e instanceof Error && e.message) || "일정을 가져오지 못했습니다. 다시 시도해 주세요.");
    } finally {
      setImporting(false);
    }
  };

  // 두 번 눌러야 해제 — 첫 클릭은 확인 문구로 바뀐다(브라우저 confirm 창은 쓰지 않음)
  const unlink = async () => {
    if (!unlinkArmed) {
      setUnlinkArmed(true);
      return;
    }
    setUnlinkError(false);
    try {
      const res = await authFetch(`${API_BASE}/api/calendar/disconnect`, { method: "DELETE" });
      if (!res.ok) throw new Error(String(res.status));
      setConnected(false);
      setOauth(null);
      setResult(null);
      setImportError(null);
    } catch {
      setUnlinkError(true);
    } finally {
      setUnlinkArmed(false);
    }
  };

  if (connected === null) return null;

  return (
    <>
      <div className={`text-[14px] ${connected ? "text-accent-ink" : "text-fg-3"}`}>{connected ? "연동됨" : "연동 안 됨"}</div>
      {oauth && <p className={`mt-1.5 text-[13px] ${OAUTH_MSG[oauth].tone}`}>{OAUTH_MSG[oauth].text}</p>}
      {connectError && <p role="alert" className="mt-1.5 text-[13px] text-danger">{connectError}</p>}

      {!connected ? (
        <>
          <p className="mt-2.5 text-[14px] leading-[1.7] text-fg-2">캘린더 읽기 권한만 요청합니다. 일정을 지우거나 고치지 않습니다.</p>
          <Button variant="primary" onClick={connect} className="mt-3.5 h-[38px] px-[18px] text-[14px]">
            Google Calendar 연동하기
          </Button>
        </>
      ) : (
        <>
          <div className="flex items-center gap-2.5 mt-3.5">
            <Segmented
              ariaLabel="가져올 기간"
              options={RANGE_OPTIONS}
              value={String(days)}
              onChange={(v) => setDays(Number(v) as (typeof RANGES)[number])}
              cellWidth={64}
              cellHeight={32}
            />
            <Button variant="primary" disabled={importing} onClick={doImport} className="h-[38px] px-4 text-[14px]">
              {importing ? "가져오는 중…" : `최근 ${days}일 일정 가져오기`}
            </Button>
          </div>
          {result && (
            <div className="grid grid-cols-4 mt-3.5 border border-line rounded-lg">
              {[
                ["가져온 일정", result.imported],
                ["중복이라 건너뜀", result.skipped_duplicate],
                ["종일 이벤트 제외", result.skipped_allday],
                ["오류", result.errors],
              ].map(([label, n]) => (
                <div key={label} className="px-3.5 py-3 border-r border-line last:border-r-0">
                  <div className="text-[12px] text-fg-4">{label}</div>
                  <div className="mt-[3px] text-[16px] font-semibold tabular-nums">{n}건</div>
                </div>
              ))}
            </div>
          )}
          {importError && <p role="alert" className="mt-2.5 text-[13px] text-danger">{importError}</p>}
          <button type="button" onClick={unlink} onBlur={() => setUnlinkArmed(false)} className="block mt-4 text-[13px] text-danger">
            {unlinkArmed ? "한 번 더 누르면 연동을 해제합니다" : "연동 해제"}
          </button>
          {unlinkError && <p role="alert" className="mt-1.5 text-[13px] text-danger">연동을 해제하지 못했습니다. 다시 시도해 주세요.</p>}
        </>
      )}
    </>
  );
}

// ── 알림 ──────────────────────────────────────────────────────────
function Notifications() {
  const { settings, loadFailed, save, saveFailed } = useUserSettings();
  const [push, setPush] = useState<PushState | null>(null);
  const [pushBusy, setPushBusy] = useState(false);
  const [pushFailed, setPushFailed] = useState(false);

  useEffect(() => {
    pushState().then(setPush).catch(() => setPush("off"));
  }, []);

  // 켜면 기존 푸시 구독(권한이 없으면 요청), 끄면 구독 해제 — 이 브라우저에만 적용된다
  const togglePush = async (on: boolean) => {
    setPushBusy(true);
    setPushFailed(false);
    try {
      if (on) setPush(await subscribePush());
      else {
        await unsubscribePush();
        setPush("off");
      }
    } catch (e) {
      console.warn("[SYNC Push] 알림 설정 실패:", e);
      setPushFailed(true);
      setPush(await pushState().catch(() => "off" as const));
    } finally {
      setPushBusy(false);
    }
  };

  const pushNote =
    push === "denied" ? <p className="mt-2 text-[13px] text-danger">브라우저 설정에서 알림을 허용해 주세요.</p>
    : push === "unsupported" ? <p className="mt-2 text-[13px] text-fg-3">이 브라우저는 알림을 지원하지 않습니다.</p>
    : pushFailed ? <p className="mt-2 text-[13px] text-danger">알림 설정을 바꾸지 못했습니다. 다시 시도해 주세요.</p>
    : null;

  return (
    <div className="flex flex-col">
      <Row title="브라우저 알림" desc="창을 닫아 두어도 넛지를 받습니다." note={pushNote} className="pb-4 border-b border-line">
        <Toggle
          label="브라우저 알림"
          checked={push === "on"}
          disabled={push === null || push === "unsupported" || pushBusy}
          onChange={togglePush}
        />
      </Row>
      <Row title="미팅 준비 브리핑" desc="상대 정보와 지난 기록을 미팅 전에 보냅니다." className="py-4 border-b border-line">
        <select
          aria-label="미팅 준비 브리핑 시점"
          value={settings?.briefing_lead_min ?? 15}
          disabled={!settings}
          onChange={(e) => save({ briefing_lead_min: Number(e.target.value) as UserSettings["briefing_lead_min"] })}
          className="flex-none h-[34px] px-2.5 border border-line-strong rounded-[7px] bg-raised text-[13px] text-fg outline-none disabled:opacity-50"
        >
          {LEADS.map((m) => <option key={m} value={m}>{m}분 전</option>)}
        </select>
      </Row>
      <Row title="회복 휴식 자동 추가" desc="쉬는 시간 없이 이어진 일정 뒤에 15분을 막아 둡니다." className="pt-4">
        <Toggle
          label="회복 휴식 자동 추가"
          checked={settings?.recovery_auto ?? true}
          disabled={!settings}
          onChange={(on) => save({ recovery_auto: on })}
        />
      </Row>
      {(loadFailed || saveFailed) && (
        <p role="alert" className="mt-3 text-[13px] text-danger">
          {loadFailed ? "알림 설정을 불러오지 못했습니다." : "설정을 저장하지 못했습니다. 다시 시도해 주세요."}
        </p>
      )}
    </div>
  );
}

// ── 화면 · 계정 ───────────────────────────────────────────────────
function ThemeRow() {
  // 헤더 토글과 같은 next-themes 상태 — 여기서 바꾸면 헤더 세그먼트도 같이 움직인다
  const { resolvedTheme, setTheme } = useTheme();
  return (
    <div className="flex items-center justify-between">
      <span className="text-[14px] text-fg">테마</span>
      <Segmented
        ariaLabel="테마"
        options={THEMES}
        value={resolvedTheme === "light" ? "light" : "dark"}
        onChange={setTheme}
        cellWidth={64}
        cellHeight={32}
      />
    </div>
  );
}

// 계정을 지우면 함께 지워지는 데이터 — 법무 문서 '계정 삭제 안내'의 목록, 앱 설정의 확인 칸과 같다
const DELETED = [
  "계정(이메일, 로그인 정보)",
  "일정, 메모, 미팅 후 평가, 일정 재배치 기록",
  "넛지, 인사이트, 행복 리포트",
  "장기 기억, 약어 사전, 지식 그래프",
  "알림 설정, 브라우저·앱 푸시 정보",
  "Google Calendar 연동 토큰, 이동 시간·이동 수단 기록",
];

function Account() {
  const { user, signOut } = useAuth();
  // 첫 누름은 확인 칸만 연다 — 확인 칸의 빨간 '계정 삭제'를 눌러야 서버에 요청한다
  const [step, setStep] = useState<"idle" | "confirm" | "deleting" | "failed">("idle");
  const deleting = step === "deleting";

  // 서버가 데이터와 계정을 지운 뒤 이 브라우저의 로그인을 지운다 — 세션이 비면 AuthGuard가 로그인 화면으로 보낸다.
  // 실패하면 확인 칸을 연 채로 두어 다시 누를 수 있다(서버는 남은 것부터 이어서 지우고, 계정이 이미 없으면 성공으로 본다)
  const remove = async () => {
    setStep("deleting");
    try {
      const res = await authFetch(`${API_BASE}/api/users/me`, { method: "DELETE" });
      if (!res.ok) throw new Error(String(res.status));
      // 네트워크 오류면 signOut이 세션을 남긴 채 error만 돌려준다 — 실패로 보여 다시 누르게 한다
      const { error } = await supabase.auth.signOut({ scope: "local" });
      if (error) throw error;
    } catch {
      setStep("failed");
    }
  };

  return (
    <>
      <div className="text-[14px] text-fg">{user?.email}</div>
      <div className="flex gap-2 mt-3.5">
        <Button variant="ghost" onClick={signOut} className="h-9 px-3.5 text-[13px]">
          로그아웃
        </Button>
      </div>
      <div className="mt-5 pt-4 border-t border-line">
        {step === "idle" ? (
          <button type="button" onClick={() => setStep("confirm")} className="text-[13px] text-danger">
            계정 삭제
          </button>
        ) : (
          <>
            <p className="text-[14px] font-semibold leading-[1.6] text-fg">계정을 삭제하면 아래 데이터가 바로 지워지고 되돌릴 수 없습니다.</p>
            <ul className="mt-2 space-y-1 pl-5 list-disc text-[13px] leading-[1.6] text-fg-2">
              {DELETED.map((d) => <li key={d}>{d}</li>)}
            </ul>
            <p className="mt-2.5 text-[13px] leading-[1.6] text-fg-3">
              Google 계정에 남은 SYNC 접근 권한은 Google 계정 관리 → 보안 → 타사 앱 및 서비스에서 지울 수 있습니다.
            </p>
            <div className="flex gap-2 mt-3.5">
              <Button variant="danger-armed" disabled={deleting} onClick={remove} className="h-9 px-3.5 text-[13px] disabled:opacity-50">
                {deleting ? "삭제 중…" : "계정 삭제"}
              </Button>
              {/* 확인 칸이 열리면 키보드 초점을 되돌릴 수 있는 '취소'에 둔다 — 누른 '계정 삭제' 글자 버튼은 사라진다 */}
              <Button variant="ghost" disabled={deleting} onClick={() => setStep("idle")} autoFocus className="h-9 px-3.5 text-[13px] disabled:opacity-50">
                취소
              </Button>
            </div>
            {step === "failed" && <p role="alert" className="mt-2 text-[13px] text-danger">계정을 삭제하지 못했습니다. 잠시 뒤 다시 시도해 주세요.</p>}
          </>
        )}
      </div>
    </>
  );
}

export default function SettingsPage() {
  return (
    <div className="h-full overflow-y-auto">
      {/* 시안의 최대 폭 820은 내용 폭 — 좌우 여백 32씩을 더해 884 */}
      <div className="max-w-[884px] mx-auto px-8 pt-7 pb-16">
        <h1 className="mb-2 text-[22px] font-semibold tracking-[-0.01em]">설정</h1>
        <Section title="Google Calendar" desc="기존 일정을 SYNC로 가져옵니다.">
          <GoogleCalendar />
        </Section>
        <Section title="알림" desc="넛지를 언제, 어떻게 받을지 정합니다.">
          <Notifications />
        </Section>
        <Section title="화면">
          <ThemeRow />
        </Section>
        <Section title="계정" last>
          <Account />
        </Section>
      </div>
    </div>
  );
}
