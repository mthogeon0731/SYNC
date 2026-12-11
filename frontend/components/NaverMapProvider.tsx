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

// SDK가 이미 초기화되었는지 — 재마운트(HMR 등) 때는 callback이 다시 오지 않는다. SSR에서는 false.
const isSdkLoaded = () =>
  typeof window !== "undefined" && !!(window as { naver?: { maps?: unknown } }).naver?.maps;

export default function NaverMapProvider({ children }: { children: React.ReactNode }) {
  // 키 유무(빌드 시 인라인)와 SDK 로드 여부를 초기값에 반영해 effect 안의 동기 setState를 없앤다.
  // SDK는 아래 effect가 붙이므로 하이드레이션 시점에는 항상 loading이라 SSR 결과와 같다.
  const [state, setState] = useState<NaverMapsState>(() =>
    !KEY_ID ? "error" : isSdkLoaded() ? "ready" : "loading",
  );

  useEffect(() => {
    // 키가 없거나 이미 초기화된 경우는 초기값으로 처리했다
    if (!KEY_ID || isSdkLoaded()) return;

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
