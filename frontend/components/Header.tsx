"use client";
// 앱 셸 헤더 — 로고·탭(선택 밑줄이 미끄러짐)·그래프 검색(⌘K/Ctrl K)·테마·알림·계정 메뉴

import Image from "next/image";
import Link from "next/link";
import Form from "next/form";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useTheme } from "next-themes";
import { useAuth } from "@/contexts/AuthContext";
import { useNudgeCenter } from "@/contexts/NudgeContext";
import Button from "@/components/ui/Button";
import Segmented from "@/components/ui/Segmented";

const TABS = [
  { label: "Home", href: "/" },
  { label: "Calendar", href: "/calendar" },
  { label: "Happiness", href: "/happiness" },
  { label: "Graph", href: "/graph" },
  { label: "Reflection", href: "/resequence" },
  { label: "Settings", href: "/settings" },
] as const;
const TAB_W = 96;

const THEMES = [
  { value: "dark", label: "다크" },
  { value: "light", label: "라이트" },
] as const;

export default function Header() {
  const pathname = usePathname();
  const router = useRouter();
  const { resolvedTheme, setTheme } = useTheme();
  const { user, signOut } = useAuth();
  const { nudges, setTab } = useNudgeCenter();
  const searchRef = useRef<HTMLInputElement>(null);
  // 검색창 글자는 주소의 ?q=를 따른다 — Graph의 '검색 지우기'로 q가 빠지면 검색창도 비운다
  const q = useSearchParams().get("q") ?? "";
  const [menuOpen, setMenuOpen] = useState(false);

  const tabIndex = TABS.findIndex((t) => (t.href === "/" ? pathname === "/" : pathname.startsWith(t.href)));
  // 헤더는 AuthGuard 안이라 클라이언트에서만 렌더된다(세션을 읽기 전엔 스피너) — navigator를 렌더 중에 읽어도 하이드레이션 불일치가 없다
  const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.userAgent);
  const email = user?.email ?? "";

  // ⌘K(Mac)·Ctrl K(그 외)는 검색창 포커스, Esc는 계정 메뉴 닫기
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.code === "KeyK") {
        e.preventDefault();
        searchRef.current?.focus();
        searchRef.current?.select();
      } else if (e.key === "Escape") {
        setMenuOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    // 계정 메뉴가 본문 위로 뜨도록 헤더 전체를 본문보다 높은 층에 둔다
    <header className="relative z-40 h-14 flex-none flex items-center gap-7 px-8 border-b border-line">
      <div className="flex items-center gap-[9px]">
        {/* 테마별 로고 두 장을 CSS로 바꿔 끼운다 — JS로 고르면 테마를 읽기 전 한 프레임 잘못된 로고가 보인다 */}
        <Image src="/sync-logo-dark.png" alt="" width={24} height={24} className="hidden dark:block rounded-md" />
        <Image src="/sync-logo-light.png" alt="" width={24} height={24} className="block dark:hidden rounded-md" />
        <span className="text-[15px] font-semibold">Sync</span>
      </div>

      <nav aria-label="주 메뉴" className="relative grid grid-cols-[repeat(6,96px)] h-14">
        {TABS.map((t, i) => (
          <Link
            key={t.href}
            href={t.href}
            aria-current={i === tabIndex ? "page" : undefined}
            className={`flex items-center justify-center text-[14px] font-medium transition-colors duration-150 ${
              i === tabIndex ? "text-fg" : "text-fg-4 hover:text-fg"
            }`}
          >
            {t.label}
          </Link>
        ))}
        {tabIndex >= 0 && (
          <span
            aria-hidden="true"
            className="absolute -bottom-px h-0.5 bg-accent transition-[left] duration-260 ease-ui"
            style={{ left: tabIndex * TAB_W, width: TAB_W }}
          />
        )}
      </nav>

      <div className="ml-auto flex items-center gap-2.5">
        {/* Enter → Graph 표 보기(/graph?q=). 빈 검색어·공백만 있는 검색어는 이동하지 않는다 */}
        <Form
          action="/graph"
          role="search"
          onSubmit={(e) => { if (!String(new FormData(e.currentTarget).get("q")).trim()) e.preventDefault(); }}
          className="flex items-center gap-2 w-[250px] h-[34px] pl-3 pr-1.5 bg-raised border border-line rounded-lg focus-within:border-line-strong transition-colors duration-150"
        >
          <input
            key={q}
            defaultValue={q}
            ref={searchRef}
            name="q"
            type="search"
            aria-label="지식 그래프 검색"
            placeholder="사람·장소·활동 검색"
            className="flex-1 min-w-0 bg-transparent outline-none text-[13px] text-fg"
          />
          <kbd className="font-sans text-[12px] text-fg-4 border border-line-strong rounded px-[5px] py-[2px] whitespace-nowrap">
            {isMac ? "⌘K" : "Ctrl K"}
          </kbd>
        </Form>

        <Segmented
          ariaLabel="테마"
          options={THEMES}
          value={resolvedTheme === "light" ? "light" : "dark"}
          onChange={setTheme}
          cellWidth={52}
          fontSize={12}
        />

        {/* Home으로 가서 넛지 영역을 '새 넛지' 탭으로 연다 */}
        <Button variant="ghost" onClick={() => { setTab("new"); router.push("/"); }} className="h-[34px] px-3 text-[13px]">
          알림
          {nudges.length > 0 && <span className="text-accent-ink font-semibold tabular-nums">{nudges.length}</span>}
        </Button>

        <div className="relative">
          <button
            type="button"
            aria-label="계정 메뉴"
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((o) => !o)}
            className="w-[34px] h-[34px] rounded-full bg-active text-fg text-[13px] font-semibold"
          >
            {email.charAt(0).toUpperCase()}
          </button>
          {menuOpen && (
            <>
              {/* 바깥을 누르면 닫힌다 */}
              <div className="fixed inset-0 z-20" onClick={() => setMenuOpen(false)} />
              <div role="menu" className="absolute right-0 top-[42px] z-30 w-60 p-1.5 bg-raised border border-line-strong rounded-[10px] shadow-pop">
                <div className="p-2.5 text-[13px] text-fg-2 border-b border-line truncate">{email}</div>
                <Link
                  href="/settings"
                  role="menuitem"
                  onClick={() => setMenuOpen(false)}
                  className="block mt-1 px-2.5 py-[9px] rounded-md text-[13px] text-fg hover:bg-hover"
                >
                  설정
                </Link>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => { setMenuOpen(false); signOut(); }}
                  className="block w-full text-left px-2.5 py-[9px] rounded-md text-[13px] text-fg hover:bg-hover"
                >
                  로그아웃
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </header>
  );
}
