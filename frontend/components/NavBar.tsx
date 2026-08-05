"use client";

import { Home, Calendar, PieChart, Shuffle, Settings } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

const menus = [
  { name: "Home",       href: "/",           icon: Home },
  { name: "Calendar",   href: "/calendar",   icon: Calendar },
  { name: "Happiness",  href: "/happiness",  icon: PieChart },
  { name: "Reflection", href: "/resequence", icon: Shuffle },
  { name: "Settings",   href: "/settings",   icon: Settings },
];

export default function NavBar() {
  const pathname = usePathname();

  return (
    <aside className="w-52 h-full bg-[#0D0F16] border-r border-white/[0.05] flex flex-col shrink-0 z-50">
      {/* 로고 */}
      <div className="px-6 py-6 flex items-center gap-2.5">
        <span className="text-lg font-black text-white tracking-tighter">Sync</span>
        <span className="text-[9px] font-black text-[#5EBFB5] tracking-[0.15em] uppercase bg-[#5EBFB5]/10 px-1.5 py-0.5 rounded">
          OS
        </span>
      </div>

      {/* 네비게이션 */}
      <nav className="flex-1 px-3 space-y-0.5">
        <div className="text-[9px] font-bold text-[#5C6478] uppercase tracking-[0.2em] px-3 py-2 mb-1">
          Navigate
        </div>
        {menus.map(({ name, href, icon: Icon }) => {
          const isActive = pathname === href;
          return (
            <Link key={name} href={href}>
              <div
                className={`flex items-center gap-3 px-3 py-2.5 rounded-xl cursor-pointer transition-all ${
                  isActive
                    ? "bg-white/[0.07] text-white border border-white/[0.08]"
                    : "text-[#5C6478] hover:text-[#9098A8] hover:bg-white/[0.03]"
                }`}
              >
                <Icon
                  size={16}
                  className={isActive ? "text-[#5EBFB5]" : ""}
                />
                <span className="text-sm font-semibold">{name}</span>
              </div>
            </Link>
          );
        })}
      </nav>

      {/* 유저 프로필 */}
      <div className="px-4 py-5 border-t border-white/[0.05]">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-full bg-[#5EBFB5]/20 border border-[#5EBFB5]/30 flex items-center justify-center shrink-0">
            <span className="text-[11px] font-black text-[#5EBFB5]">N</span>
          </div>
          <div className="min-w-0">
            <div className="text-xs font-bold text-[#E0E0E0] truncate">Nayo Ahn</div>
            <div className="text-[10px] text-[#5C6478]">Free Plan</div>
          </div>
        </div>
      </div>
    </aside>
  );
}
