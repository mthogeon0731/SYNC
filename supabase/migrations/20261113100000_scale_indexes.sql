-- 사용자가 늘 때 전체 스캔이 되는 조회에 인덱스를 건다 (워커의 전체 사용자 조회, FK 확인, 사용자별 리포트 조회).
--
-- 2026-11-13 운영 DB 인덱스 조회 기준: schedules에는 PK와 google_event_id 부분 인덱스뿐이고, nudges는 PK와 미읽음 부분 인덱스,
-- happiness_reports는 PK뿐이다. (schedules(user_id, date)·nudges(user_id)는 20261112162800_owner_fk_and_cleanup.sql에 있다.)
-- 지금은 행 수가 적어(schedules 약 240행) 바로 만들어진다. 테이블이 커진 뒤에 추가하는 인덱스는 쓰기를 막지 않도록
-- 트랜잭션 밖에서 create index concurrently로 만든다.

-- 워커가 5분마다 두 번 전체 사용자의 일정을 날짜 + 시각 범위로 읽고(미팅 준비 넛지·회복 넛지),
-- 야간 증류가 그날 일정이 있는 사용자를 날짜로 읽는다 — 인덱스가 없으면 틱마다 schedules 전체를 훑는다
create index if not exists schedules_date_hour_idx on public.schedules (date, hour);

-- 일정을 지울 때 nudges.schedule_id FK 확인이 nudges 전체를 훑지 않게 (Supabase 어드바이저: 인덱스 없는 FK)
create index if not exists nudges_schedule_id_idx on public.nudges (schedule_id);

-- 사용자별 리포트 조회(최근 리포트·주 단위 리포트)와 사용자 삭제 시 FK 확인 (Supabase 어드바이저: 인덱스 없는 FK)
create index if not exists happiness_reports_user_id_created_at_idx
  on public.happiness_reports (user_id, created_at desc);
