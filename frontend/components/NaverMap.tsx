"use client";

import { useEffect, useRef } from "react";
import { useNaverMaps } from "@/components/NaverMapProvider";

declare global {
  interface Window {
    naver: {
      maps: {
        Map: new (el: HTMLElement, opts: object) => object;
        LatLng: new (lat: number, lng: number) => object;
        Marker: new (opts: object) => void;
        Service: {
          geocode: (
            opts: { query: string },
            cb: (
              status: string,
              res: {
                v2: {
                  addresses: Array<{
                    x: string;
                    y: string;
                    roadAddress: string;
                  }>;
                };
              }
            ) => void
          ) => void;
          Status: { OK: string };
        };
      };
    };
  }
}

interface Props {
  address?: string;
  locationName?: string;
  /** 장소명으로 지오코딩 성공 시 → 도로명 주소 반환 (DB 저장용) */
  onAddressResolved?: (roadAddress: string) => void;
  /** 지오코딩 성공 시 항상 호출 → Tmap 경로 계산에 필요한 좌표 */
  onGeocodeSuccess?: (lat: number, lng: number) => void;
  className?: string;
}

export default function NaverMap({
  address,
  locationName,
  onAddressResolved,
  onGeocodeSuccess,
  className = "",
}: Props) {
  const state = useNaverMaps();
  const containerRef = useRef<HTMLDivElement>(null);

  const addressCbRef = useRef(onAddressResolved);
  const coordsCbRef  = useRef(onGeocodeSuccess);
  useEffect(() => {
    addressCbRef.current = onAddressResolved;
    coordsCbRef.current  = onGeocodeSuccess;
  });

  useEffect(() => {
    if (state !== "ready" || !containerRef.current) return;

    const query = address || locationName;
    if (!query) return;

    const { naver } = window;

    naver.maps.Service.geocode({ query }, (status, response) => {
      if (status !== naver.maps.Service.Status.OK) return;

      const result = response.v2.addresses[0];
      if (!result || !containerRef.current) return;

      const lat = parseFloat(result.y);
      const lng = parseFloat(result.x);
      const latlng = new naver.maps.LatLng(lat, lng);

      const map = new naver.maps.Map(containerRef.current, {
        center: latlng,
        zoom: 16,
      });
      new naver.maps.Marker({ position: latlng, map });

      // 좌표 콜백: 항상 (address 지오코딩 포함) — Tmap 경로 계산에 사용
      coordsCbRef.current?.(lat, lng);

      // 주소 콜백: locationName으로 지오코딩했을 때만 — DB address 저장
      if (!address && result.roadAddress) {
        addressCbRef.current?.(result.roadAddress);
      }
    });

    return () => {
      if (containerRef.current) containerRef.current.innerHTML = "";
    };
  }, [state, address, locationName]);

  const query = address || locationName;

  if (!query) {
    return (
      <div className={`flex flex-col items-center justify-center text-slate-400 ${className}`}>
        <span className="text-2xl mb-1">📍</span>
        <span className="text-sm font-semibold">위치 정보 없음</span>
      </div>
    );
  }

  if (state === "error") {
    return (
      <div className={`flex items-center justify-center text-slate-400 ${className}`}>
        <span className="text-sm font-semibold">{query}</span>
      </div>
    );
  }

  return <div ref={containerRef} className={className} />;
}
