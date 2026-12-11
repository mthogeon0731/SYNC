-- 이동 시간 캐시 — 같은 좌표 쌍의 Tmap 결과(도보·대중교통·자차)를 저장해 다시 묻지 않는다.
--
-- - route_key는 소수 4자리(약 11m)로 반올림한 "출발위도,출발경도>도착위도,도착경도"다. 사용자와 무관한 공용 캐시라 user_id가 없다.
-- - modes는 수단별 원본 결과 {walk, transit, drive}다(없는 수단은 null). 선호 수단은 사용자마다 달라 저장하지 않는다.
-- - expires_at이 지난 행은 백엔드가 읽지 않고, 같은 좌표 쌍을 다시 물을 때 덮어쓴다.
-- - 백엔드(service_role) 전용이다. RLS는 켜고 정책은 두지 않으며, anon·authenticated 권한을 회수한다(user_settings와 같은 방식).
-- - 추가형 변경이다. 테이블이 없으면 백엔드는 캐시 없이 Tmap을 직접 부르므로 코드와 어느 쪽을 먼저 적용해도 된다.

create table public.travel_time_cache (
  route_key  text        primary key,
  modes      jsonb       not null,
  expires_at timestamptz not null
);

alter table public.travel_time_cache enable row level security;

revoke all on table public.travel_time_cache from anon, authenticated;
