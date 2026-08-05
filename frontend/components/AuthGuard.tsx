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

  if (loading) {
    return (
      <div className="flex h-screen w-full items-center justify-center bg-[#12141C]">
        <div className="w-5 h-5 rounded-full border-2 border-[#5EBFB5] border-t-transparent animate-spin" />
      </div>
    );
  }

  if (!session) return null;

  return <>{children}</>;
}
