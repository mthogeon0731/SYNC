// 공통 버튼 — 시안의 버튼 모양(primary·tint·ghost·text·link·danger)을 variant로 고르고, 높이·여백·글자 크기는 호출부가 정한다
import type { ButtonHTMLAttributes } from "react";

const VARIANTS = {
  primary: "bg-accent text-on-accent font-semibold enabled:hover:bg-accent-hover disabled:bg-active disabled:text-fg-4",
  tint: "bg-accent-tint border border-accent-line text-accent-ink font-semibold",
  ghost: "border border-line-strong text-fg-2 enabled:hover:bg-hover",
  text: "text-fg-4 enabled:hover:text-fg",
  link: "text-accent-ink",
  danger: "border border-line-strong text-danger",
  // 두 번 눌러야 실행되는 버튼의 확인 단계
  "danger-armed": "border border-danger bg-danger-tint text-danger",
} as const;

export type ButtonVariant = keyof typeof VARIANTS;

type Props = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant };

export default function Button({ variant = "ghost", type = "button", className = "", ...props }: Props) {
  return (
    <button
      type={type}
      className={`inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg transition-colors duration-150 disabled:cursor-not-allowed ${VARIANTS[variant]} ${className}`}
      {...props}
    />
  );
}
