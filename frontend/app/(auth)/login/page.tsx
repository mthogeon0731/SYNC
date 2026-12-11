"use client";
// 로그인 — 이메일·비밀번호로 Supabase 로그인. 오류는 입력 아래 13px 한 줄

import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import Button from "@/components/ui/Button";
import { supabase } from "@/lib/supabaseClient";
import Field from "../Field";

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
    <>
      <h1 className="mt-8 text-[15px] font-semibold">로그인</h1>
      <form onSubmit={handleLogin} className="mt-4 flex flex-col gap-3">
        <Field label="이메일" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" placeholder="you@example.com" />
        <Field label="비밀번호" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" />
        {error && <p role="alert" className="text-[13px] text-danger">{error}</p>}
        <Button type="submit" variant="primary" disabled={loading} className="w-full h-10 mt-1 text-[14px]">
          {loading ? "로그인 중…" : "로그인"}
        </Button>
      </form>
      <p className="mt-6 text-center text-[13px] text-fg-3">
        계정이 없으신가요?{" "}
        <Link href="/signup" className="text-accent-ink">
          회원가입
        </Link>
      </p>
    </>
  );
}
