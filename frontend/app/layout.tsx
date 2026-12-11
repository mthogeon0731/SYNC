import type { Metadata } from "next";
import Providers from "./providers";
// Pretendard 가변 글꼴 self-host — 화면에 쓰인 글자 범위(unicode-range)의 woff2만 받는다
import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "Sync OS",
  description: "AI Life OS - 초개인화 장기 기억 및 넛지 엔진",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="ko" className="antialiased" suppressHydrationWarning>
      <body>
        <Providers>
          {children}
        </Providers>
      </body>
    </html>
  );
}
