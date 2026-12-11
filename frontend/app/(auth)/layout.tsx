// 로그인·회원가입 틀 — 테마를 따르는 가운데 384px 한 열, 맨 위에 테마별 로고 40px와 'Sync'
import Image from "next/image";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen flex items-center justify-center px-4 py-12 text-[14px] leading-[normal]">
      <div className="w-full max-w-[384px]">
        <div className="flex flex-col items-center">
          {/* 테마별 로고 두 장을 CSS로 바꿔 끼운다 — 헤더와 같은 방식 */}
          <Image src="/sync-logo-dark.png" alt="" width={40} height={40} priority className="hidden dark:block rounded-[10px]" />
          <Image src="/sync-logo-light.png" alt="" width={40} height={40} priority className="block dark:hidden rounded-[10px]" />
          <span className="mt-3 text-[22px] font-semibold tracking-[-0.01em]">Sync</span>
        </div>
        {children}
      </div>
    </div>
  );
}
