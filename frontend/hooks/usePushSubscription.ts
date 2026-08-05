"use client";

import { useEffect } from "react";
import { authFetch } from "@/lib/authFetch";

const API = "http://localhost:8000";

/** URL-safe base64 → Uint8Array (PushManager.subscribe applicationServerKey 포맷) */
function urlBase64ToUint8Array(base64: string): Uint8Array {
  const padding = "=".repeat((4 - (base64.length % 4)) % 4);
  const normalized = (base64 + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = window.atob(normalized);
  return Uint8Array.from([...raw].map((c) => c.charCodeAt(0)));
}

export function usePushSubscription() {
  useEffect(() => {
    // Push API 미지원 브라우저 (Safari 구버전 등) 조용히 스킵
    if (typeof window === "undefined") return;
    if (!("serviceWorker" in navigator) || !("PushManager" in window)) return;

    const setup = async () => {
      try {
        // 1. 서비스 워커 등록
        const registration = await navigator.serviceWorker.register("/sw.js");

        // 2. 백엔드에서 VAPID 공개키 수신
        const keyRes = await authFetch(`${API}/api/push/vapid-public-key`);
        if (!keyRes.ok) return;
        const { public_key } = await keyRes.json();

        // 3. 기존 구독 확인 — 이미 구독 중이면 재등록 스킵
        const existing = await registration.pushManager.getSubscription();
        if (existing) return;

        // 4. OS 알림 권한 요청
        const permission = await Notification.requestPermission();
        if (permission !== "granted") return;

        // 5. Push 구독 생성
        const subscription = await registration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: urlBase64ToUint8Array(public_key) as unknown as BufferSource,
        });

        // 6. 구독 정보를 백엔드에 저장
        const sub = subscription.toJSON();
        if (!sub.keys?.p256dh || !sub.keys?.auth) return;

        await authFetch(`${API}/api/push/subscribe`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            endpoint: sub.endpoint,
            p256dh: sub.keys.p256dh,
            auth: sub.keys.auth,
          }),
        });
      } catch (err) {
        // 알림 거부, 네트워크 오류 등 비치명적 오류 — 조용히 처리
        console.warn("[SYNC Push] 구독 설정 실패:", err);
      }
    };

    setup();
  }, []); // 마운트 1회만 실행
}
