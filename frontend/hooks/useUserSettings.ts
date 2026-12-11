// 알림 설정 조회·변경 훅 — GET/PATCH /api/users/settings (미팅 준비 브리핑 시점·회복 휴식 자동 추가). 바꾸면 화면부터 바꾸고 실패하면 되돌린다
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { authFetch, API_BASE } from "@/lib/authFetch";

export interface UserSettings {
  briefing_lead_min: 10 | 15 | 30;
  recovery_auto: boolean;
}

const KEY = ["user-settings"] as const;
const SETTINGS_URL = `${API_BASE}/api/users/settings`;

export function useUserSettings() {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: KEY,
    queryFn: async (): Promise<UserSettings> => {
      const res = await authFetch(SETTINGS_URL);
      if (!res.ok) throw new Error(`설정 조회 실패 (${res.status})`);
      return res.json();
    },
  });

  const mutation = useMutation({
    mutationFn: async (patch: Partial<UserSettings>): Promise<UserSettings> => {
      const res = await authFetch(SETTINGS_URL, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
      if (!res.ok) throw new Error(`설정 저장 실패 (${res.status})`);
      return res.json();
    },
    onMutate: async (patch) => {
      await queryClient.cancelQueries({ queryKey: KEY });
      const prev = queryClient.getQueryData<UserSettings>(KEY);
      if (prev) queryClient.setQueryData<UserSettings>(KEY, { ...prev, ...patch });
      return { prev };
    },
    onError: (_err, _patch, ctx) => {
      if (ctx?.prev) queryClient.setQueryData(KEY, ctx.prev);
    },
    onSuccess: (saved) => queryClient.setQueryData(KEY, saved),
  });

  return {
    settings: query.data,
    loadFailed: query.isError,
    save: mutation.mutate,
    saveFailed: mutation.isError,
  };
}
