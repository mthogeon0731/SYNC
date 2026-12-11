-- 클라이언트 역할(anon·authenticated)의 public 스키마 권한을 모두 회수한다 — 데이터는 백엔드(service_role)만 읽고 쓴다.
--
-- 배경: 웹·앱은 Supabase를 인증에만 쓰고 테이블을 직접 읽지 않는다(supabase.from·rpc 호출 없음).
-- 그런데 초기 테이블 9개에는 Supabase 기본 권한(anon·authenticated에 ALL)이 남아 있어서
--   - 로그인한 사용자가 공개 키와 자기 토큰으로 /rest/v1에 직접 붙어, API의 입력 검증·사용 한도를 건너뛰고
--     자기 행을 쓰거나 user_google_tokens의 자기 refresh token을 읽을 수 있었고
--   - 공개 키만으로 GraphQL 스키마 조회에 테이블 이름이 보였다.
-- 데이터를 바꾸지 않는 권한 변경이다. RLS는 켠 채로 두고(권한이 다시 열려도 행을 막는 두 번째 방어선) 기존 정책도 지우지 않는다.
-- 되돌리려면 필요한 테이블에만 grant select, insert, update, delete … to authenticated 를 다시 준다.
-- 적용 뒤 supabase/tests/client_grants_check.sql이 0행이어야 한다.

revoke all on all tables    in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;
revoke all on all functions in schema public from anon, authenticated, public;

-- 앞으로 만드는 테이블·시퀀스·함수도 닫힌 채로 시작한다 (Supabase 문서 "Securing your API"의 기본 권한 회수).
-- service_role 기본 권한은 남긴다 — 백엔드가 이 역할로만 접근하므로 새 테이블마다 따로 주지 않아도 되게.
alter default privileges for role postgres in schema public revoke all on tables    from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on sequences from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on functions from anon, authenticated;

-- 주의: PostgreSQL은 새 함수에 PUBLIC 실행 권한을 기본으로 주고, 이 기본값은 스키마 단위로는 회수되지 않는다
-- (전역으로 회수하면 postgres가 다른 스키마에 만드는 함수·확장까지 닫혀 범위가 너무 넓다).
-- 그래서 함수를 만드는 마이그레이션은 지금처럼 함수마다 아래 한 줄을 직접 적는다(graph_evidence_layer.sql과 같은 방식).
--   revoke all on function public.<이름>(<인자>) from public, anon, authenticated;
-- 빠뜨리면 client_grants_check.sql에 function_grant 행으로 나온다.
