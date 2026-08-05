"use client";

import { createContext, useContext, useEffect, useState } from "react";

type NaverMapsState = "loading" | "ready" | "error";

const NaverMapsContext = createContext<NaverMapsState>("loading");

export function useNaverMaps(): NaverMapsState {
  return useContext(NaverMapsContext);
}

// 구버전: openapi.map.naver.com?ncpClientId=
// 신버전: oapi.map.naver.com?ncpKeyId=
const KEY_ID    = process.env.NEXT_PUBLIC_NAVER_MAPS_CLIENT_ID ?? "";
const SCRIPT_ID = "naver-maps-sdk";
const CALLBACK  = "__naverMapsReady__";

export default function NaverMapProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<NaverMapsState>("loading");

  useEffect(() => {
    if (!KEY_ID) {
      setState("error");
      return;
    }

    // 이미 초기화 완료된 경우 즉시 ready
    if ((window as { naver?: { maps?: unknown } }).naver?.maps) {
      setState("ready");
      return;
    }

    // 공식 문서 권장: callback 파라미터로 SDK 완전 초기화 후 호출
    (window as unknown as Record<string, unknown>)[CALLBACK] = () => setState("ready");

    // 인증 실패 감지 핸들러 (공식 문서 제공)
    (window as unknown as Record<string, unknown>).navermap_authFailure = () => {
      console.error("[NaverMap] 인증 실패: ncpKeyId 또는 등록 도메인을 확인하세요.");
      setState("error");
    };

    // 이미 스크립트 태그가 있으면 이벤트만 구독
    if (document.getElementById(SCRIPT_ID)) return;

    const script = document.createElement("script");
    script.id  = SCRIPT_ID;
    // 신버전 URL: oapi.map.naver.com + ncpKeyId
    script.src = `https://oapi.map.naver.com/openapi/v3/maps.js?ncpKeyId=${KEY_ID}&submodules=geocoder&callback=${CALLBACK}`;
    script.async  = true;
    script.onerror = () => setState("error");
    document.head.appendChild(script);

    return () => {
      delete (window as unknown as Record<string, unknown>)[CALLBACK];
    };
  }, []);

  return (
    <NaverMapsContext.Provider value={state}>
      {children}
    </NaverMapsContext.Provider>
  );
}
