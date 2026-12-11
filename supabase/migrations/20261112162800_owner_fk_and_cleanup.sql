-- 소유자 없는 일정을 지우고, 사용자 테이블 4개에 auth.users FK(ON DELETE CASCADE)를 건다.
--
-- 배경: schedules·nudges·transport_logs·push_subscriptions에는 auth.users FK가 없다. 그래서
--   - 계정을 지운 뒤에도 만료 전 access token(최대 1시간)으로 이 테이블에 행이 다시 생기고 아무도 지우지 않으며
--   - 대시보드에서 사용자를 지우면 일정이 그대로 남는다.
-- FK가 생기면 없는 사용자의 행은 넣을 수 없고(삽입이 실패), 사용자를 지우면 함께 지워진다.
--
-- !! 이 파일은 데이터를 지운다. 적용 전에 아래 조회로 지워질 행을 확인한다 (2026-11-13 기준 112건) !!
--   select coalesce(user_id::text, '(null)') as owner, count(*), min(date), max(date)
--   from public.schedules s
--   where s.user_id is null or not exists (select 1 from auth.users u where u.id = s.user_id)
--   group by 1 order by 2 desc;
-- 2026-11-13 조회 결과: user_id NULL 12건(2026-04-02~03 초기 개발) + auth.users에 없는 사용자 100명 × 1건
-- (2026-04-12, backend/tests/benchmark_scheduler.py가 임의 UUID로 넣은 더미). 나머지 세 테이블은 고아 0건.
--
-- 지우지 않는 것: 개발용 더미 사용자 00000000-0000-0000-0000-000000000000(비밀번호 없음)와 그 일정 36건.
--   DEV_MODE가 이 id로 행을 넣으므로, 이 사용자를 지우면 로컬 DEV_MODE의 쓰기가 FK 위반으로 실패한다.
--   DEV_MODE를 더 쓰지 않을 때 대시보드에서 사용자를 지우면 일정도 FK로 함께 지워진다.
-- 적용 뒤에는 benchmark_scheduler.py처럼 임의 user_id로 넣는 스크립트가 실패한다(운영 DB에 더미가 쌓이지 않게 되는 의도된 변화).

-- 안전장치: 사용자 목록이 비어 보이거나 지울 행이 조회 때보다 훨씬 많으면 아무것도 지우지 않고 멈춘다.
do $guard$
declare
  n integer;
begin
  if not exists (select 1 from auth.users) then
    raise exception 'auth.users가 비어 보인다 — 일정을 전부 지우게 되므로 중단';
  end if;
  select count(*) into n
  from public.schedules s
  where s.user_id is null or not exists (select 1 from auth.users u where u.id = s.user_id);
  if n > 150 then
    raise exception '지울 일정이 %건 — 2026-11-13 조회(112건)보다 훨씬 많다. 위 조회로 확인한 뒤 이 상한을 고쳐 다시 실행', n;
  end if;
end
$guard$;

delete from public.schedules s
where s.user_id is null
   or not exists (select 1 from auth.users u where u.id = s.user_id);

-- FK는 NULL을 검사하지 않으므로 네 테이블 모두 NOT NULL로 묶는다 (운영 DB에서 schedules만 NULL 허용이었다. 나머지는 이미 NOT NULL이라 변화 없음)
alter table public.schedules          alter column user_id set not null;
alter table public.nudges             alter column user_id set not null;
alter table public.transport_logs     alter column user_id set not null;
alter table public.push_subscriptions alter column user_id set not null;

alter table public.schedules
  add constraint schedules_user_id_fkey foreign key (user_id) references auth.users (id) on delete cascade;
alter table public.nudges
  add constraint nudges_user_id_fkey foreign key (user_id) references auth.users (id) on delete cascade;
alter table public.transport_logs
  add constraint transport_logs_user_id_fkey foreign key (user_id) references auth.users (id) on delete cascade;
alter table public.push_subscriptions
  add constraint push_subscriptions_user_id_fkey foreign key (user_id) references auth.users (id) on delete cascade;

-- FK 칼럼 인덱스 — 연쇄 삭제와 사용자별 조회가 전체 스캔이 되지 않게.
-- (push_subscriptions·transport_logs에는 user_id로 시작하는 인덱스가 이미 있다. schedules·nudges는 부분 인덱스뿐이다.)
create index if not exists schedules_user_id_date_idx on public.schedules (user_id, date);
create index if not exists nudges_user_id_idx on public.nudges (user_id);
