import type { NextConfig } from "next";

// 모든 응답에 붙이는 보안 헤더.
// script-src·connect-src까지 묶는 CSP는 네이버 지도 SDK가 쓰는 도메인을 실제 화면에서 확인한 뒤 따로 넣는다.
const securityHeaders = [
  // 다른 사이트가 이 화면을 iframe에 올리지 못하게(클릭재킹). X-Frame-Options는 같은 뜻의 구형 헤더
  { key: "Content-Security-Policy", value: "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Strict-Transport-Security", value: "max-age=31536000" },
  // 위치는 이동 시간 계산에 쓰므로 이 사이트에만 허용하고, 쓰지 않는 기능은 끈다
  { key: "Permissions-Policy", value: "geolocation=(self), camera=(), microphone=(), payment=(), usb=()" },
];

const nextConfig: NextConfig = {
  poweredByHeader: false,
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
