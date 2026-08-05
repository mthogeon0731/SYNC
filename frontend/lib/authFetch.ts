/**
 * 공통 인증 fetch 래퍼.
 *
 * supabase.auth.getSession()으로 현재 세션을 가져와
 * Authorization: Bearer 헤더를 자동 주입한다.
 * 세션이 없으면 (미로그인 / SSR) 헤더 없이 요청을 전송한다.
 */
import { supabase } from "@/lib/supabaseClient";

export async function authFetch(url: string, options: RequestInit = {}): Promise<Response> {
  const { data: { session } } = await supabase.auth.getSession();
  const token = session?.access_token ?? null;

  const headers = new Headers(options.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  return fetch(url, { ...options, headers });
}
