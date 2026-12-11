-- 사용자별 지식 그래프 '근거 층' — 일정(사건)을 사람·장소·카테고리·시간대 노드와 잇고, 건수·평균 별점은 schedules 원본에서 집계한다.
--
-- 기존 LTM(user_ltm JSON)을 대체하지 않고 보강한다.
-- - 일정 1건 = event 노드 1개(schedule_id FK). 별점·날짜의 원본은 schedules라서 엣지에 weight를 쌓지 않는다.
--   누적 합은 별점 수정·일정 삭제·시간대 이동 때 어긋나기 때문이다.
-- - 엣지는 연관(WITH 사람, AT 장소, IN 카테고리, DURING 시간대)만 둔다. 인과(DRAINS/CAUSES)는 만들지 않는다.
-- - 조회는 1-hop(개체 ← 일정)과 고정 2엣지 조인(카테고리 ← 일정 → 시간대)만 한다. 재귀 순회는 없다.
-- - 백엔드(service_role) 전용이다. RPC는 SECURITY INVOKER + search_path 고정이고,
--   anon·authenticated에서는 테이블·함수 권한을 모두 회수한다(로그인한 클라이언트의 /rest/v1/rpc 호출 차단).

create table public.graph_nodes (
  id          bigint generated always as identity primary key,
  user_id     uuid not null references auth.users (id) on delete cascade,
  node_type   text not null check (node_type in ('event', 'person', 'place', 'category', 'timeslot')),
  key         text not null check (key <> ''),   -- 정규화 키 (인물은 backend context.person_key, 장소는 공백 제거·소문자, event는 schedule_id)
  label       text not null,                     -- 표시용 원문
  schedule_id uuid references public.schedules (id) on delete cascade,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  constraint graph_nodes_user_type_key unique (user_id, node_type, key),
  constraint graph_nodes_event_has_schedule check ((node_type = 'event') = (schedule_id is not null))
);

-- 일정 1건에 event 노드 1개 (중복 집계 방지) + schedules 삭제 연쇄용 FK 인덱스
create unique index graph_nodes_schedule_id_key on public.graph_nodes (schedule_id) where schedule_id is not null;

create table public.graph_edges (
  source_id bigint not null references public.graph_nodes (id) on delete cascade,
  relation  text   not null check (relation in ('WITH', 'AT', 'IN', 'DURING')),
  target_id bigint not null references public.graph_nodes (id) on delete cascade,
  primary key (source_id, relation, target_id)
);

-- 개체 → 일정 역방향 조회 + target FK 연쇄용
create index graph_edges_target_id_idx on public.graph_edges (target_id);

create function public.graph_set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $fn$
begin
  new.updated_at := now();
  return new;
end
$fn$;

create trigger graph_nodes_set_updated_at
  before update on public.graph_nodes
  for each row execute function public.graph_set_updated_at();

-- 일정 → 그래프 투영. 일정마다 event 노드와 개체 노드를 업서트하고 그 일정의 엣지를 통째로 교체한다(멱등).
-- p_events: [{"schedule_id": uuid, "title": text, "links": [{"type", "key", "label", "relation"}, ...]}, ...]
-- 본인 소유가 아니거나 이미 삭제된 일정은 건너뛴다. 반환값은 투영한 일정 수.
create function public.graph_project_events(p_user_id uuid, p_events jsonb)
returns integer
language plpgsql
security invoker
set search_path = ''
as $fn$
declare
  ev      jsonb;
  v_sid   uuid;
  v_event bigint;
  v_done  integer := 0;
begin
  for ev in select value from jsonb_array_elements(coalesce(p_events, '[]'::jsonb)) loop
    v_sid := (ev ->> 'schedule_id')::uuid;
    if not exists (select 1 from public.schedules s where s.id = v_sid and s.user_id = p_user_id) then
      continue;
    end if;

    insert into public.graph_nodes (user_id, node_type, key, label, schedule_id)
    values (p_user_id, 'event', v_sid::text, coalesce(ev ->> 'title', ''), v_sid)
    on conflict (user_id, node_type, key) do update set label = excluded.label
    returning id into v_event;

    -- (type, key) 순서로 업서트해 동시 투영 간 잠금 순서를 고정한다
    insert into public.graph_nodes (user_id, node_type, key, label)
    select distinct on (l ->> 'type', l ->> 'key')
           p_user_id, l ->> 'type', l ->> 'key', coalesce(l ->> 'label', l ->> 'key')
    from jsonb_array_elements(coalesce(ev -> 'links', '[]'::jsonb)) as l
    order by l ->> 'type', l ->> 'key'
    on conflict (user_id, node_type, key) do update set label = excluded.label
      where public.graph_nodes.label is distinct from excluded.label;

    delete from public.graph_edges where source_id = v_event;

    insert into public.graph_edges (source_id, relation, target_id)
    select v_event, l ->> 'relation', n.id
    from jsonb_array_elements(coalesce(ev -> 'links', '[]'::jsonb)) as l
    join public.graph_nodes n
      on n.user_id = p_user_id and n.node_type = l ->> 'type' and n.key = l ->> 'key'
    on conflict do nothing;

    v_done := v_done + 1;
  end loop;
  return v_done;
end
$fn$;

-- 개체(인물·장소 등) ← 일정 1-hop. 개체별 일정 건수·별점 건수·평균 별점·마지막 날짜.
-- p_until까지의 일정만 세고, p_exclude(지금 준비 중인 일정 등)는 뺀다.
create function public.get_connected_insights(
  p_user_id   uuid,
  p_node_type text,
  p_keys      text[],
  p_until     date default null,
  p_exclude   uuid default null
)
returns table (key text, label text, events bigint, rated bigint, avg_rating numeric, last_date date)
language sql
stable
security invoker
set search_path = ''
as $fn$
  select a.key, a.label, count(*), count(s.rating), round(avg(s.rating)::numeric, 1), max(s.date)
  from public.graph_nodes a
  join public.graph_edges e  on e.target_id = a.id
  join public.graph_nodes ev on ev.id = e.source_id and ev.node_type = 'event'
  join public.schedules s    on s.id = ev.schedule_id and s.user_id = p_user_id
  where a.user_id = p_user_id
    and a.node_type = p_node_type
    and a.key = any (p_keys)
    and (p_until is null or s.date <= p_until)
    and (p_exclude is null or s.id <> p_exclude)
  group by a.key, a.label
$fn$;

-- 카테고리 ← 일정 → 시간대 (고정 2엣지). 카테고리 × 시간대별 별점 건수·평균. 별점 있는 일정만.
create function public.get_slot_evidence(p_user_id uuid, p_categories text[])
returns table (category text, timeslot text, rated bigint, avg_rating numeric)
language sql
stable
security invoker
set search_path = ''
as $fn$
  select c.key, t.key, count(*), round(avg(s.rating)::numeric, 1)
  from public.graph_nodes c
  join public.graph_edges ec on ec.target_id = c.id and ec.relation = 'IN'
  join public.graph_edges et on et.source_id = ec.source_id and et.relation = 'DURING'
  join public.graph_nodes t  on t.id = et.target_id
  join public.graph_nodes ev on ev.id = ec.source_id
  join public.schedules s    on s.id = ev.schedule_id and s.user_id = p_user_id
  where c.user_id = p_user_id
    and c.node_type = 'category'
    and c.key = any (p_categories)
    and s.rating is not null
  group by c.key, t.key
$fn$;

-- 권한: 백엔드(service_role)만. RLS는 켜되 정책을 두지 않아 anon·authenticated는 행도 볼 수 없다.
alter table public.graph_nodes enable row level security;
alter table public.graph_edges enable row level security;

revoke all on table public.graph_nodes, public.graph_edges from anon, authenticated;
revoke all on sequence public.graph_nodes_id_seq from anon, authenticated;

revoke all on function
  public.graph_set_updated_at(),
  public.graph_project_events(uuid, jsonb),
  public.get_connected_insights(uuid, text, text[], date, uuid),
  public.get_slot_evidence(uuid, text[])
from public, anon, authenticated;

grant execute on function
  public.graph_project_events(uuid, jsonb),
  public.get_connected_insights(uuid, text, text[], date, uuid),
  public.get_slot_evidence(uuid, text[])
to service_role;
