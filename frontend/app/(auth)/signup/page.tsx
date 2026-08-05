"use client";

import { useState } from "react";
import Link from "next/link";
import { supabase } from "@/lib/supabaseClient";

const ERROR_MAP: Record<string, string> = {
  "User already registered":    "이미 가입된 이메일입니다. 로그인해 주세요.",
  "Password should be at least": "비밀번호는 6자 이상이어야 합니다.",
  "Unable to validate email":   "올바른 이메일 형식을 입력해 주세요.",
  "Too many requests":          "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.",
};

function mapError(msg: string): string {
  for (const [key, val] of Object.entries(ERROR_MAP)) {
    if (msg.includes(key)) return val;
  }
  return msg;
}

export default function SignupPage() {
  const [email, setEmail]       = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm]   = useState("");
  const [error, setError]       = useState("");
  const [success, setSuccess]   = useState(false);
  const [loading, setLoading]   = useState(false);

  const handleSignup = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");

    if (password !== confirm) {
      setError("비밀번호가 일치하지 않습니다.");
      return;
    }
    if (password.length < 6) {
      setError("비밀번호는 6자 이상이어야 합니다.");
      return;
    }

    setLoading(true);
    const { error } = await supabase.auth.signUp({ email, password });

    if (error) {
      setError(mapError(error.message));
      setLoading(false);
      return;
    }

    setSuccess(true);
    setLoading(false);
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
        {success ? (
          /* 가입 성공 — 이메일 인증 안내 */
          <div className="text-center py-4">
            <div className="w-12 h-12 rounded-2xl bg-[#5EBFB5]/10 border border-[#5EBFB5]/20 flex items-center justify-center mx-auto mb-4">
              <span className="text-2xl">✉️</span>
            </div>
            <h2 className="text-[#E0E0E0] font-bold text-lg mb-2">인증 메일을 보냈습니다</h2>
            <p className="text-[#9098A8] text-sm leading-relaxed">
              <span className="text-[#5EBFB5] font-semibold">{email}</span>으로 전송된<br />
              인증 링크를 클릭하면 로그인할 수 있습니다.
            </p>
            <Link
              href="/login"
              className="inline-block mt-6 text-[12px] text-[#5EBFB5] font-bold hover:underline"
            >
              로그인 페이지로 →
            </Link>
          </div>
        ) : (
          <>
            <h2 className="text-[#E0E0E0] font-bold text-lg mb-6">회원가입</h2>

            <form onSubmit={handleSignup} className="space-y-4">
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
                  비밀번호 <span className="text-[#5C6478] normal-case font-normal">(6자 이상)</span>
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

              <div>
                <label className="block text-[10px] font-bold text-[#9098A8] uppercase tracking-wider mb-1.5">
                  비밀번호 확인
                </label>
                <input
                  type="password"
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  required
                  placeholder="••••••••"
                  className={`w-full bg-white/[0.05] border rounded-xl px-4 py-3 text-sm text-[#E0E0E0] placeholder-[#5C6478] outline-none transition-colors ${
                    confirm && confirm !== password
                      ? "border-red-500/40 focus:border-red-500/60"
                      : "border-white/[0.08] focus:border-[#5EBFB5]/50 focus:ring-1 focus:ring-[#5EBFB5]/20"
                  }`}
                />
                {confirm && confirm !== password && (
                  <p className="text-[11px] text-red-400 mt-1">비밀번호가 일치하지 않습니다.</p>
                )}
              </div>

              {error && (
                <div className="bg-red-500/10 border border-red-500/20 rounded-xl px-4 py-3">
                  <p className="text-[12px] text-red-400">{error}</p>
                </div>
              )}

              <button
                type="submit"
                disabled={loading || (confirm.length > 0 && confirm !== password)}
                className="w-full py-3 rounded-xl bg-[#5EBFB5] text-[#12141C] font-black text-sm tracking-wide hover:bg-[#4DAOA0] transition-colors disabled:opacity-50 disabled:cursor-not-allowed mt-2"
              >
                {loading ? (
                  <span className="flex items-center justify-center gap-2">
                    <span className="w-4 h-4 rounded-full border-2 border-[#12141C] border-t-transparent animate-spin" />
                    가입 중...
                  </span>
                ) : "가입하기"}
              </button>
            </form>
          </>
        )}
      </div>

      {!success && (
        <p className="text-center text-[12px] text-[#5C6478] mt-6">
          이미 계정이 있으신가요?{" "}
          <Link href="/login" className="text-[#5EBFB5] font-bold hover:underline">
            로그인
          </Link>
        </p>
      )}
    </div>
  );
}
