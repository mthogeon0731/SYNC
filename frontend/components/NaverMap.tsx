"use client";

import { useEffect, useRef, useState } from "react";
import { useNaverMaps } from "@/components/NaverMapProvider";

declare global {
  interface Window {
    naver: {
      maps: {
        Map: new (el: HTMLElement, opts: object) => { destroy?: () => void };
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
  // 지오코딩 결과가 없던 질의 — 질의가 바뀌면 자연히 불일치하므로 따로 초기화하지 않는다
  const [failedQuery, setFailedQuery] = useState<string | null>(null);

  const addressCbRef = useRef(onAddressResolved);
  const coordsCbRef  = useRef(onGeocodeSuccess);
  useEffect(() => {
    addressCbRef.current = onAddressResolved;
    coordsCbRef.current  = onGeocodeSuccess;
  });

  useEffect(() => {
    const el = containerRef.current;
    if (state !== "ready" || !el) return;

    const query = address || locationName;
    if (!query) return;

    const { naver } = window;
    // 질의가 바뀌거나 언마운트된 뒤 늦게 온 응답은 버린다(오래된 좌표가 저장되지 않도록)
    let cancelled = false;
    let map: { destroy?: () => void } | null = null;

    naver.maps.Service.geocode({ query }, (status, response) => {
      if (cancelled) return;

      const result = status === naver.maps.Service.Status.OK ? response.v2.addresses[0] : undefined;
      if (!result) {
        setFailedQuery(query);
        return;
      }

      const lat = parseFloat(result.y);
      const lng = parseFloat(result.x);
      const latlng = new naver.maps.LatLng(lat, lng);

      map = new naver.maps.Map(el, {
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
      cancelled = true;
      map?.destroy?.();
      el.innerHTML = "";
    };
  }, [state, address, locationName]);

  const query = address || locationName;

  // 장소가 없으면 그리지 않는다 — 모달이 '장소가 없어…' 문장으로 대신 알린다
  if (!query) return null;

  // SDK 오류이거나 지오코딩 결과가 0건·오류면 빈 지도 박스 대신 질의 문자열을 보여 준다
  if (state === "error" || failedQuery === query) {
    return (
      <div className={`flex items-center justify-center px-4 text-center text-[13px] text-fg-4 ${className}`}>
        {query}
      </div>
    );
  }

  return <div ref={containerRef} className={className} />;
}
