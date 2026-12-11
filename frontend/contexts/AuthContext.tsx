"use client";

import { createContext, useContext, useEffect, useState, useCallback, ReactNode } from "react";
import { Session, User } from "@supabase/supabase-js";
import { useQueryClient } from "@tanstack/react-query";
import { supabase } from "@/lib/supabaseClient";
import { unsubscribePush } from "@/lib/push";

interface AuthContextType {
  session: Session | null;
  user: User | null;
  loading: boolean;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const queryClient = useQueryClient();

  useEffect(() => {
    // 로그아웃하거나 다른 계정으로 바뀌면 이전 사용자의 쿼리 캐시(행복 리포트 등)를 비움
    // — queryKey에 사용자 구분이 없어 같은 탭의 다음 사용자에게 그대로 보이던 문제
    let lastUserId: string | undefined;
    const applySession = (next: Session | null) => {
      if (lastUserId && lastUserId !== next?.user.id) queryClient.clear();
      lastUserId = next?.user.id;
      setSession(next);
    };

    supabase.auth.getSession().then(({ data: { session } }) => {
      applySession(session);
      setLoading(false);
    });

    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, session) => {
      applySession(session);
    });

    return () => subscription.unsubscribe();
  }, [queryClient]);

  const signOut = useCallback(async () => {
    // 세션이 있을 때 구독부터 끊는다 — 그대로 두면 로그아웃한 뒤에도 이 브라우저로 넛지(미팅 상대·메모)가 계속 온다.
    // API가 응답하지 않아도 로그아웃이 미뤄지지 않게 3초까지만 기다린다 (남은 구독은 다음 발송 때 만료로 지워진다)
    await Promise.race([
      unsubscribePush(false).catch(() => {}),
      new Promise((resolve) => setTimeout(resolve, 3000)),
    ]);
    const { error } = await supabase.auth.signOut();
    // 서버에 닿지 못하면 세션이 그대로 남는다 — 이 브라우저의 세션만이라도 지워 다음 사람이 계정에 들어가지 못하게
    if (error) await supabase.auth.signOut({ scope: "local" });
  }, []);

  return (
    <AuthContext.Provider value={{ session, user: session?.user ?? null, loading, signOut }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
