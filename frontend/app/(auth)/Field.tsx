// 로그인·회원가입 입력 칸 — 위 라벨(13 fg-3) + h40 입력. 일정 상세 모달의 입력과 같은 모양
import type { InputHTMLAttributes } from "react";

export default function Field({ label, hint, ...props }: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string }) {
  return (
    <label className="block">
      <span className="block mb-2 text-[13px] text-fg-3">
        {label}
        {hint && <span className="text-fg-4"> {hint}</span>}
      </span>
      <input
        {...props}
        className="w-full h-10 px-3 bg-raised border border-line-strong rounded-lg text-[14px] text-fg outline-none focus:border-accent-line transition-colors duration-150"
      />
    </label>
  );
}
