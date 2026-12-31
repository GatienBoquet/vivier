-- A small to-do application: enough tables, policies, functions and files to exercise every service.
create table lists (
  id bigint generated always as identity primary key,
  name text not null unique,
  details jsonb not null default '{}'
);
create table todos (
  id bigint generated always as identity primary key,
  title text not null,
  done boolean not null default false,
  list_id bigint references lists,
  owner uuid default auth.uid()
);
-- One row at most per to-do, so that it embeds as an object and not as a list.
create table notes (todo_id bigint primary key references todos, body text not null);

alter table lists enable row level security;
alter table todos enable row level security;
alter table notes enable row level security;
create policy "everyone reads lists" on lists for select using (true);
create policy "everyone reads finished to-dos" on todos for select to anon using (done);
create policy "people own their to-dos" on todos for all to authenticated using (owner = (select auth.uid())) with check (owner = (select auth.uid()));
create policy "everyone reads notes" on notes for select using (true);
grant select on lists, notes to anon, authenticated;
grant select on todos to anon;
grant all on todos to authenticated;
grant all on lists, todos, notes to service_role;

create function add(a int, b int default 1) returns int language sql immutable as 'select a + b';
create function search(word text) returns setof todos language sql stable as $$ select * from todos where title like '%' || word || '%' $$;
create function first_list() returns lists language sql stable as 'select * from lists order by id limit 1';
create function whoami() returns uuid language sql stable as 'select auth.uid()';
create function touch() returns void language sql as '';

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('pictures', 'pictures', true, 1000000, array['image/*']), ('papers', 'papers', false, null, null);
create policy "people own the files under their id" on storage.objects for all to authenticated
  using (name like (select auth.uid()) || '/%') with check (name like (select auth.uid()) || '/%');
