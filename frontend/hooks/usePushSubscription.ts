"use client";

import { useEffect } from "react";
import { pushOptedOut, pushSupported, subscribePush } from "@/lib/push";

/** 앱 진입 때 한 번 — 이 브라우저를 넛지 푸시에 구독하고 서버에 묶는다. Settings에서 끈 브라우저는 건너뛴다 */
export function usePushSubscription() {
  useEffect(() => {
    // Push API 미지원 브라우저 (Safari 구버전 등) 조용히 스킵
    if (!pushSupported() || pushOptedOut()) return;
    // 알림 거부, 네트워크 오류 등 비치명적 오류 — 조용히 처리
    subscribePush().catch((err) => console.warn("[SYNC Push] 구독 설정 실패:", err));
  }, []); // 마운트 1회만 실행
}
