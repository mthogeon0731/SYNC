"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/contexts/AuthContext";

export default function AuthGuard({ children }: { children: React.ReactNode }) {
  const { session, loading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !session) {
      router.replace("/login");
    }
  }, [session, loading, router]);

  // 세션을 읽는 동안은 빈 배경만 둔다 — 시안은 반복 애니메이션(스피너)을 쓰지 않는다
  if (loading || !session) return null;

  return <>{children}</>;
}
