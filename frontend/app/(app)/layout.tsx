import Header from "@/components/Header";
import AuthGuard from "@/components/AuthGuard";
import NaverMapProvider from "@/components/NaverMapProvider";
import { DateProvider } from "@/contexts/DateContext";
import { NudgeProvider } from "@/contexts/NudgeContext";
import { PushSubscriber } from "./PushSubscriber";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <AuthGuard>
      {/* 네이버 지도 SDK(외부 스크립트)는 로그인한 화면에서만 받는다 — 비밀번호를 넣는 로그인·가입 화면에는 싣지 않는다 */}
      <NaverMapProvider>
        <DateProvider>
          <NudgeProvider>
            {/* 화면 높이 고정, 최소 폭 1280px — 스크롤은 각 영역 안에서만 생긴다.
                기본 글자 14px·줄 높이 normal은 시안과 같게 — Tailwind 기본(1.5)이면 고정 높이 칸(별점 막대 등)이 눌린다 */}
            <div className="h-screen min-w-[1280px] flex flex-col overflow-hidden text-[14px] leading-[normal]">
              <Header />
              <PushSubscriber />
              <main className="flex-1 min-h-0 relative overflow-hidden">
                {children}
              </main>
            </div>
          </NudgeProvider>
        </DateProvider>
      </NaverMapProvider>
    </AuthGuard>
  );
}
