"use client";
// 회원가입 — 이메일·비밀번호로 Supabase 가입. 오류는 입력 아래 13px 한 줄, 인증 메일을 보내면 안내로 바뀐다

import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import Button from "@/components/ui/Button";
import { supabase } from "@/lib/supabaseClient";
import Field from "../Field";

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
  const router = useRouter();
  const [email, setEmail]       = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm]   = useState("");
  const [error, setError]       = useState("");
  const [success, setSuccess]   = useState(false);
  const [loading, setLoading]   = useState(false);

  const mismatch = confirm.length > 0 && confirm !== password;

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
    const { data, error } = await supabase.auth.signUp({ email, password });

    if (error) {
      setError(mapError(error.message));
      setLoading(false);
      return;
    }

    // 이메일 확인이 켜진 프로젝트는 기존 이메일 재가입에도 error 없이 identities가 빈 user를 준다(계정 열거 방지)
    if (data.user?.identities?.length === 0) {
      setError(ERROR_MAP["User already registered"]);
      setLoading(false);
      return;
    }

    // 이메일 확인을 끈 프로젝트는 바로 세션이 생기므로 인증 메일 안내 대신 홈으로 보낸다
    if (data.session) {
      router.replace("/");
      return;
    }

    setSuccess(true);
    setLoading(false);
  };

  if (success) {
    return (
      <>
        <h1 className="mt-8 text-[15px] font-semibold">인증 메일을 보냈습니다</h1>
        <p className="mt-3 text-[14px] leading-[1.7] text-fg-2">
          <span className="text-accent-ink">{email}</span>으로 보낸 인증 링크를 누르면 로그인할 수 있습니다.
        </p>
        <p className="mt-6 text-center text-[13px]">
          <Link href="/login" className="text-accent-ink">
            로그인 페이지로
          </Link>
        </p>
      </>
    );
  }

  // 오류는 한 줄 — 제출 오류가 없으면 비밀번호 확인 불일치를 바로 보여 준다
  const shownError = error || (mismatch ? "비밀번호가 일치하지 않습니다." : "");

  return (
    <>
      <h1 className="mt-8 text-[15px] font-semibold">회원가입</h1>
      <form onSubmit={handleSignup} className="mt-4 flex flex-col gap-3">
        <Field label="이메일" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" placeholder="you@example.com" />
        <Field label="비밀번호" hint="(6자 이상)" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="new-password" />
        <Field label="비밀번호 확인" type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required autoComplete="new-password" />
        {shownError && <p role="alert" className="text-[13px] text-danger">{shownError}</p>}
        <Button type="submit" variant="primary" disabled={loading || mismatch} className="w-full h-10 mt-1 text-[14px]">
          {loading ? "가입 중…" : "가입하기"}
        </Button>
      </form>
      <p className="mt-6 text-center text-[13px] text-fg-3">
        이미 계정이 있으신가요?{" "}
        <Link href="/login" className="text-accent-ink">
          로그인
        </Link>
      </p>
    </>
  );
}
