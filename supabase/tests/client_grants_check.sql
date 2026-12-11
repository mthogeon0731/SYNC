-- 클라이언트 권한 점검 — public 스키마에서 anon·authenticated가 가진 권한과 RLS가 꺼진 테이블을 나열한다. 0행이면 통과.
--
-- 실행: revoke_client_grants 마이그레이션 적용 뒤, 그리고 테이블·함수를 새로 만든 뒤마다 SQL Editor에서 실행한다.
-- 읽기 전용 조회다. 행이 나오면 그 객체에 revoke(또는 enable row level security)가 빠진 것이다.
-- 함수는 PUBLIC으로 열린 것도 anon·authenticated 행으로 잡힌다.
select 'table_grant' as problem, c.relname::text as object, r.rolname::text as role
from pg_class c
join pg_namespace n on n.oid = c.relnamespace
cross join (select rolname from pg_roles where rolname in ('anon', 'authenticated')) r
where n.nspname = 'public'
  and c.relkind in ('r', 'p', 'v', 'm')
  and has_table_privilege(r.rolname, c.oid, 'select, insert, update, delete, truncate, references, trigger')
union all
select 'sequence_grant', c.relname::text, r.rolname::text
from pg_class c
join pg_namespace n on n.oid = c.relnamespace
cross join (select rolname from pg_roles where rolname in ('anon', 'authenticated')) r
where n.nspname = 'public'
  and c.relkind = 'S'
  and has_sequence_privilege(r.rolname, c.oid, 'usage, select, update')
union all
select 'function_grant', p.proname::text || '(' || pg_get_function_identity_arguments(p.oid) || ')', r.rolname::text
from pg_proc p
join pg_namespace n on n.oid = p.pronamespace
cross join (select rolname from pg_roles where rolname in ('anon', 'authenticated')) r
where n.nspname = 'public'
  and has_function_privilege(r.rolname, p.oid, 'execute')
union all
select 'rls_off', c.relname::text, ''
from pg_class c
join pg_namespace n on n.oid = c.relnamespace
where n.nspname = 'public'
  and c.relkind in ('r', 'p')
  and not c.relrowsecurity
order by 1, 2, 3;
