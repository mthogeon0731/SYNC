-- 지식 그래프 근거 층 점검 — 테스트 일정으로 투영·집계·사용자 격리·권한·제약·연쇄 삭제를 확인하고, 끝에서 예외를 던져 전부 되돌린다(아무것도 남지 않음).
--
-- 실행: 마이그레이션 적용 후 SQL Editor(또는 Supabase MCP execute_sql)에서 이 파일 전체를 실행한다.
-- 결과는 오류 메시지로 나온다. 'GRAPH_CHECK PASS …'면 통과, 'GRAPH_CHECK FAIL n …'이면 n번 점검 실패.
-- PASS도 테스트 데이터를 되돌리려고 일부러 오류로 끝낸다. auth.users에 계정이 2개 이상 있어야 한다.
do $chk$
declare
  u1 uuid;
  u2 uuid;
  s1 uuid := gen_random_uuid();
  s2 uuid := gen_random_uuid();
  s3 uuid := gen_random_uuid();
  payload jsonb;
  n  integer;
  r  record;
  t  text;
  ts timestamptz;
  fn text;
  ok boolean;
begin
  select id into u1 from auth.users order by created_at limit 1;
  select id into u2 from auth.users order by created_at offset 1 limit 1;
  if u2 is null then
    raise exception 'GRAPH_CHECK SKIP: auth.users 계정이 2개 이상 필요합니다';
  end if;

  -- 테스트 일정(u1). 키에 'check-' 접두어를 붙여 실제 데이터와 섞이지 않게 한다.
  insert into public.schedules (id, user_id, title, date, hour, duration, category, with_who, rating) values
    (s1, u1, 'check IR 1차', '2026-10-01',  9, 1, 'check-work',  'check-kim', 4),
    (s2, u1, 'check IR 2차', '2026-10-15', 10, 1, 'check-work',  'check-kim', 2),
    (s3, u1, 'check 스터디', '2026-10-20', 19, 2, 'check-study', 'check-lee', null);

  payload := format($j$[
    {"schedule_id": "%s", "title": "check IR 1차", "links": [
      {"type": "person",   "key": "check-kim",   "label": "김대표",        "relation": "WITH"},
      {"type": "category", "key": "check-work",  "label": "check-work",    "relation": "IN"},
      {"type": "timeslot", "key": "Morning",     "label": "오전(06~12시)", "relation": "DURING"}]},
    {"schedule_id": "%s", "title": "check IR 2차", "links": [
      {"type": "person",   "key": "check-kim",   "label": "김 대표님",     "relation": "WITH"},
      {"type": "person",   "key": "check-kim",   "label": "김대표",        "relation": "WITH"},
      {"type": "category", "key": "check-work",  "label": "check-work",    "relation": "IN"},
      {"type": "timeslot", "key": "Morning",     "label": "오전(06~12시)", "relation": "DURING"}]},
    {"schedule_id": "%s", "title": "check 스터디", "links": [
      {"type": "person",   "key": "check-lee",   "label": "이팀장",        "relation": "WITH"},
      {"type": "category", "key": "check-study", "label": "check-study",   "relation": "IN"},
      {"type": "timeslot", "key": "Evening",     "label": "저녁(17~21시)", "relation": "DURING"}]}
  ]$j$, s1, s2, s3)::jsonb;

  -- 이하 백엔드와 같은 service_role 권한으로 실행한다
  set local role service_role;

  -- 1. 투영: 3건 모두 처리되고, 같은 인물 키는 노드 하나로 합쳐진다(s2 links 안의 중복 포함)
  n := public.graph_project_events(u1, payload);
  if n <> 3 then raise exception 'GRAPH_CHECK FAIL 1: 투영 %건 (기대 3)', n; end if;
  select count(*) into n from public.graph_nodes where user_id = u1 and node_type = 'person' and key like 'check-%';
  if n <> 2 then raise exception 'GRAPH_CHECK FAIL 1: 인물 노드 %개 (기대 2)', n; end if;

  -- 2. 인물 1-hop 집계: check-kim 2건, 별점 2건, 평균 (4+2)/2 = 3.0, 마지막 10/15. p_until·p_exclude 반영
  select * into r from public.get_connected_insights(u1, 'person', array['check-kim']);
  if r.events is distinct from 2::bigint or r.rated is distinct from 2::bigint
     or r.avg_rating is distinct from 3.0 or r.last_date is distinct from date '2026-10-15' then
    raise exception 'GRAPH_CHECK FAIL 2: 인물 집계 %', row_to_json(r);
  end if;
  select * into r from public.get_connected_insights(u1, 'person', array['check-kim'], date '2026-10-10');
  if r.events is distinct from 1::bigint or r.avg_rating is distinct from 4.0 then
    raise exception 'GRAPH_CHECK FAIL 2: p_until 반영 안 됨 %', row_to_json(r);
  end if;
  select * into r from public.get_connected_insights(u1, 'person', array['check-kim'], null, s1);
  if r.events is distinct from 1::bigint or r.avg_rating is distinct from 2.0 then
    raise exception 'GRAPH_CHECK FAIL 2: p_exclude 반영 안 됨 %', row_to_json(r);
  end if;

  -- 3. 사용자 격리: 다른 사용자 id로 조회하면 0건, 남의 일정은 투영되지 않는다
  select count(*) into n from public.get_connected_insights(u2, 'person', array['check-kim', 'check-lee']);
  if n <> 0 then raise exception 'GRAPH_CHECK FAIL 3: 다른 사용자 인물 조회 %건 (기대 0)', n; end if;
  select count(*) into n from public.get_slot_evidence(u2, array['check-work', 'check-study']);
  if n <> 0 then raise exception 'GRAPH_CHECK FAIL 3: 다른 사용자 시간대 조회 %건 (기대 0)', n; end if;
  n := public.graph_project_events(u2, payload);
  if n <> 0 then raise exception 'GRAPH_CHECK FAIL 3: 남의 일정 투영 %건 (기대 0)', n; end if;
  select count(*) into n from public.graph_nodes where user_id = u2 and key like 'check-%';
  if n <> 0 then raise exception 'GRAPH_CHECK FAIL 3: 다른 사용자에게 노드 %개 생김', n; end if;

  -- 4. 카테고리 × 시간대 집계: 별점 있는 일정만 → check-work 오전 2건 평균 3.0 (check-study는 별점 없음)
  select string_agg(format('%s|%s|%s|%s', category, timeslot, rated, avg_rating), ',' order by category, timeslot)
    into t from public.get_slot_evidence(u1, array['check-work', 'check-study']);
  if t is distinct from 'check-work|Morning|2|3.0' then
    raise exception 'GRAPH_CHECK FAIL 4: 시간대 집계 %', t;
  end if;

  -- 5. 제약: 중복 인물 노드, 한 일정의 event 노드 2개, event가 아닌 노드의 schedule_id를 막는다
  ok := false;
  begin
    insert into public.graph_nodes (user_id, node_type, key, label) values (u1, 'person', 'check-kim', 'dup');
  exception when unique_violation then ok := true;
  end;
  if not ok then raise exception 'GRAPH_CHECK FAIL 5: 중복 인물 노드가 들어감'; end if;
  ok := false;
  begin
    insert into public.graph_nodes (user_id, node_type, key, label, schedule_id) values (u1, 'event', 'check-other', 'dup', s1);
  exception when unique_violation then ok := true;
  end;
  if not ok then raise exception 'GRAPH_CHECK FAIL 5: 한 일정에 event 노드가 2개 들어감'; end if;
  ok := false;
  begin
    insert into public.graph_nodes (user_id, node_type, key, label, schedule_id) values (u1, 'person', 'check-x', 'x', s1);
  exception when check_violation then ok := true;
  end;
  if not ok then raise exception 'GRAPH_CHECK FAIL 5: event가 아닌 노드에 schedule_id가 들어감'; end if;

  -- 6. 재투영: s1을 check-study·저녁으로 바꾸면 엣지가 교체되고, 같은 일정을 거듭 투영해도 엣지 수는 그대로다
  n := public.graph_project_events(u1, format($j$[{"schedule_id": "%s", "title": "check IR 1차", "links": [
      {"type": "person",   "key": "check-kim",   "label": "김대표",        "relation": "WITH"},
      {"type": "category", "key": "check-study", "label": "check-study",   "relation": "IN"},
      {"type": "timeslot", "key": "Evening",     "label": "저녁(17~21시)", "relation": "DURING"}]}]$j$, s1)::jsonb);
  n := public.graph_project_events(u1, jsonb_build_array(payload -> 1));
  n := public.graph_project_events(u1, jsonb_build_array(payload -> 1));
  select count(*) into n
    from public.graph_edges e join public.graph_nodes ev on ev.id = e.source_id
   where ev.schedule_id = s2;
  if n <> 3 then raise exception 'GRAPH_CHECK FAIL 6: s2 엣지 %개 (기대 3)', n; end if;
  select string_agg(format('%s|%s|%s|%s', category, timeslot, rated, avg_rating), ',' order by category, timeslot)
    into t from public.get_slot_evidence(u1, array['check-work', 'check-study']);
  if t is distinct from 'check-study|Evening|1|4.0,check-work|Morning|1|2.0' then
    raise exception 'GRAPH_CHECK FAIL 6: 재투영 후 시간대 집계 %', t;
  end if;

  -- 7. 연쇄 삭제: 일정을 지우면 event 노드와 엣지가 사라지고 집계에서 빠진다
  delete from public.schedules where id = s2;
  select count(*) into n from public.graph_nodes where schedule_id = s2;
  if n <> 0 then raise exception 'GRAPH_CHECK FAIL 7: 삭제된 일정의 event 노드가 남음'; end if;
  select * into r from public.get_connected_insights(u1, 'person', array['check-kim']);
  if r.events is distinct from 1::bigint or r.avg_rating is distinct from 4.0 then
    raise exception 'GRAPH_CHECK FAIL 7: 삭제 후 인물 집계 %', row_to_json(r);
  end if;

  -- 8. updated_at 트리거
  update public.graph_nodes set updated_at = timestamptz '2000-01-01 00:00:00+00'
   where user_id = u1 and node_type = 'person' and key = 'check-kim'
  returning updated_at into ts;
  if ts is null or ts <= timestamptz '2000-01-01 00:00:00+00' then
    raise exception 'GRAPH_CHECK FAIL 8: updated_at 트리거가 동작하지 않음 (%)', ts;
  end if;

  -- 9. 함수 보안 설정(SECURITY INVOKER + search_path 고정)과 권한(service_role만)
  select count(*) into n from pg_catalog.pg_proc p
   where p.pronamespace = 'public'::regnamespace
     and p.proname in ('graph_set_updated_at', 'graph_project_events', 'get_connected_insights', 'get_slot_evidence')
     and not p.prosecdef and p.proconfig @> array['search_path=""'];
  if n <> 4 then raise exception 'GRAPH_CHECK FAIL 9: INVOKER + search_path 고정 함수 %개 (기대 4)', n; end if;
  foreach fn in array array['public.graph_project_events(uuid, jsonb)',
                            'public.get_connected_insights(uuid, text, text[], date, uuid)',
                            'public.get_slot_evidence(uuid, text[])'] loop
    if has_function_privilege('anon', fn, 'execute') or has_function_privilege('authenticated', fn, 'execute')
       or not has_function_privilege('service_role', fn, 'execute') then
      raise exception 'GRAPH_CHECK FAIL 9: % 실행 권한이 잘못됨', fn;
    end if;
  end loop;
  foreach fn in array array['public.graph_nodes', 'public.graph_edges'] loop
    if has_table_privilege('anon', fn, 'select') or has_table_privilege('authenticated', fn, 'select')
       or has_table_privilege('authenticated', fn, 'insert') then
      raise exception 'GRAPH_CHECK FAIL 9: % 테이블 권한이 남아 있음', fn;
    end if;
  end loop;

  -- 10. 로그인한 클라이언트(authenticated)가 PostgREST로 부르는 상황 재현 → 권한 거부(42501)
  ok := false;
  begin
    set local role authenticated;
    ok := current_user = 'authenticated';
    perform * from public.get_connected_insights(u1, 'person', array['check-kim']);
    raise exception 'GRAPH_CHECK FAIL 10: authenticated가 get_connected_insights를 실행함';
  exception when insufficient_privilege then null;
  end;
  if not ok then raise exception 'GRAPH_CHECK FAIL 10: authenticated 역할로 전환하지 못해 점검 불가'; end if;
  ok := false;
  begin
    set local role authenticated;
    ok := current_user = 'authenticated';
    perform 1 from public.graph_nodes limit 1;
    raise exception 'GRAPH_CHECK FAIL 10: authenticated가 graph_nodes를 읽음';
  exception when insufficient_privilege then null;
  end;
  if not ok then raise exception 'GRAPH_CHECK FAIL 10: authenticated 역할로 전환하지 못해 점검 불가'; end if;

  raise exception 'GRAPH_CHECK PASS: 10개 항목 통과 (투영·인물 집계·사용자 격리·시간대 집계·제약·재투영·연쇄 삭제·updated_at·함수 보안·클라이언트 차단). 테스트 데이터는 이 예외로 롤백됨';
end
$chk$;
