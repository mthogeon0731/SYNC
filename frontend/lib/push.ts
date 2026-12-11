// 브라우저 푸시 구독 — 앱 진입 때 자동 구독(PushSubscriber)과 Settings '브라우저 알림' 스위치가 같은 함수를 쓴다
import { authFetch, API_BASE } from "@/lib/authFetch";

export type PushState = "unsupported" | "denied" | "off" | "on";

// 사용자가 Settings에서 끈 브라우저 표시 — 없으면 앱에 들어올 때마다 다시 구독돼 '끄기'가 풀린다
const OFF_KEY = "sync-push-off";

export const pushSupported = () =>
  typeof window !== "undefined" && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

export function pushOptedOut(): boolean {
  try {
    return localStorage.getItem(OFF_KEY) === "1";
  } catch {
    return false;
  }
}

function setOptedOut(off: boolean) {
  try {
    if (off) localStorage.setItem(OFF_KEY, "1");
    else localStorage.removeItem(OFF_KEY);
  } catch {
    // 저장소를 못 쓰는 창(시크릿 등)에서는 이번 방문 동안만 적용된다
  }
}

/** URL-safe base64 → Uint8Array (PushManager.subscribe applicationServerKey 포맷) */
function urlBase64ToUint8Array(base64: string): Uint8Array {
  const padding = "=".repeat((4 - (base64.length % 4)) % 4);
  const normalized = (base64 + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = window.atob(normalized);
  return Uint8Array.from([...raw].map((c) => c.charCodeAt(0)));
}

// 서비스 워커 등록은 같은 스크립트면 기존 등록을 돌려준다(멱등)
const registration = () => navigator.serviceWorker.register("/sw.js");

/** 이 브라우저가 지금 넛지 푸시를 받는지 — 권한 허용 + 구독 있음 + 끄지 않음 */
export async function pushState(): Promise<PushState> {
  if (!pushSupported()) return "unsupported";
  if (Notification.permission === "denied") return "denied";
  if (pushOptedOut() || Notification.permission !== "granted") return "off";
  const sub = await (await registration()).pushManager.getSubscription();
  return sub ? "on" : "off";
}

/** 구독을 만들거나(권한이 없으면 요청) 기존 구독을 서버에 다시 묶는다. 서버 저장은 endpoint 기준 upsert라 멱등이다 */
export async function subscribePush(): Promise<PushState> {
  if (!pushSupported()) return "unsupported";
  setOptedOut(false);
  const reg = await registration();
  const keyRes = await authFetch(`${API_BASE}/api/push/vapid-public-key`);
  if (!keyRes.ok) throw new Error(`VAPID 공개키 조회 실패 (${keyRes.status})`);
  const { public_key } = await keyRes.json();

  let sub = await reg.pushManager.getSubscription();
  if (!sub) {
    const permission = await Notification.requestPermission();
    if (permission !== "granted") return permission === "denied" ? "denied" : "off";
    sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(public_key) as unknown as BufferSource,
    });
  }

  const json = sub.toJSON();
  if (!json.keys?.p256dh || !json.keys?.auth) throw new Error("구독 키가 없습니다");
  const res = await authFetch(`${API_BASE}/api/push/subscribe`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ endpoint: json.endpoint, p256dh: json.keys.p256dh, auth: json.keys.auth }),
  });
  if (!res.ok) throw new Error(`구독 서버 등록 실패 (${res.status})`);
  return "on";
}

/**
 * 서버의 구독을 지우고 이 브라우저의 구독도 지운다.
 * remember(기본, Settings에서 끌 때)면 앱에 다시 들어와도 구독하지 않게 표시해 둔다.
 * 로그아웃 때는 remember 없이 부른다 — 다음에 로그인한 사람은 다시 구독된다.
 */
export async function unsubscribePush(remember = true): Promise<void> {
  if (remember) setOptedOut(true);
  if (!pushSupported()) return;
  const sub = await (await registration()).pushManager.getSubscription();
  if (!sub) return;
  const json = sub.toJSON();
  if (json.keys?.p256dh && json.keys?.auth) {
    const res = await authFetch(`${API_BASE}/api/push/unsubscribe`, {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ endpoint: json.endpoint, p256dh: json.keys.p256dh, auth: json.keys.auth }),
    });
    if (!res.ok) console.warn("[SYNC Push] 구독 서버 해제 실패:", res.status);
  }
  await sub.unsubscribe();
}
