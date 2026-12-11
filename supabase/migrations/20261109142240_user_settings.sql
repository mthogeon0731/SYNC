-- 사용자별 알림 설정 — 미팅 준비 브리핑 시점(분)과 회복 휴식 자동 추가. 행이 없으면 백엔드가 기본값(15분·켜짐)을 쓴다.
--
-- - Settings 탭의 '미팅 준비 브리핑'(10·15·30분 전)과 '회복 휴식 자동 추가'를 저장한다. 사용자당 한 행이다.
-- - 백엔드(service_role) 전용이다. RLS는 켜고 정책은 두지 않으며, anon·authenticated 권한을 회수한다(graph_evidence_layer와 같은 방식).
-- - 추가형 변경이다. 지금 운영 중인 코드는 이 테이블을 읽지 않으므로 먼저 적용해도 영향이 없다.

create table public.user_settings (
  user_id           uuid        primary key references auth.users (id) on delete cascade,
  briefing_lead_min smallint    not null default 15 check (briefing_lead_min in (10, 15, 30)),
  recovery_auto     boolean     not null default true,
  updated_at        timestamptz not null default now()
);

alter table public.user_settings enable row level security;

revoke all on table public.user_settings from anon, authenticated;
