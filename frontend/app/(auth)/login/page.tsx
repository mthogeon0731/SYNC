"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { supabase } from "@/lib/supabaseClient";

const ERROR_MAP: Record<string, string> = {
  "Invalid login credentials": "이메일 또는 비밀번호가 올바르지 않습니다.",
  "Email not confirmed":        "이메일 인증이 필요합니다. 메일함을 확인해 주세요.",
  "Too many requests":          "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.",
};

function mapError(msg: string): string {
  for (const [key, val] of Object.entries(ERROR_MAP)) {
    if (msg.includes(key)) return val;
  }
  return msg;
}

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail]       = useState("");
  const [password, setPassword] = useState("");
  const [error, setError]       = useState("");
  const [loading, setLoading]   = useState(false);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);

    const { error } = await supabase.auth.signInWithPassword({ email, password });

    if (error) {
      setError(mapError(error.message));
      setLoading(false);
      return;
    }

    router.replace("/");
  };

  return (
    <div className="w-full max-w-sm">
      {/* 로고 */}
      <div className="text-center mb-10">
        <p className="text-[10px] font-black text-[#5EBFB5] uppercase tracking-[0.3em] mb-1">AI Life OS</p>
        <h1 className="text-3xl font-black text-[#E0E0E0] tracking-tight">SYNC</h1>
      </div>

      {/* 카드 */}
      <div className="bg-[#1A1D28]/80 backdrop-blur-xl border border-white/[0.08] rounded-2xl p-8 shadow-[0_0_40px_rgba(0,0,0,0.4)]">
        <h2 className="text-[#E0E0E0] font-bold text-lg mb-6">로그인</h2>

        <form onSubmit={handleLogin} className="space-y-4">
          <div>
            <label className="block text-[10px] font-bold text-[#9098A8] uppercase tracking-wider mb-1.5">
              이메일
            </label>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              placeholder="you@example.com"
              className="w-full bg-white/[0.05] border border-white/[0.08] rounded-xl px-4 py-3 text-sm text-[#E0E0E0] placeholder-[#5C6478] outline-none focus:border-[#5EBFB5]/50 focus:ring-1 focus:ring-[#5EBFB5]/20 transition-colors"
            />
          </div>

          <div>
            <label className="block text-[10px] font-bold text-[#9098A8] uppercase tracking-wider mb-1.5">
              비밀번호
            </label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              placeholder="••••••••"
              className="w-full bg-white/[0.05] border border-white/[0.08] rounded-xl px-4 py-3 text-sm text-[#E0E0E0] placeholder-[#5C6478] outline-none focus:border-[#5EBFB5]/50 focus:ring-1 focus:ring-[#5EBFB5]/20 transition-colors"
            />
          </div>

          {error && (
            <div className="bg-red-500/10 border border-red-500/20 rounded-xl px-4 py-3">
              <p className="text-[12px] text-red-400">{error}</p>
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full py-3 rounded-xl bg-[#5EBFB5] text-[#12141C] font-black text-sm tracking-wide hover:bg-[#4DAOA0] transition-colors disabled:opacity-50 disabled:cursor-not-allowed mt-2"
          >
            {loading ? (
              <span className="flex items-center justify-center gap-2">
                <span className="w-4 h-4 rounded-full border-2 border-[#12141C] border-t-transparent animate-spin" />
                로그인 중...
              </span>
            ) : "로그인"}
          </button>
        </form>
      </div>

      <p className="text-center text-[12px] text-[#5C6478] mt-6">
        계정이 없으신가요?{" "}
        <Link href="/signup" className="text-[#5EBFB5] font-bold hover:underline">
          회원가입
        </Link>
      </p>
    </div>
  );
}
