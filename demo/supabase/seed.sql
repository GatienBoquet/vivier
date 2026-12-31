insert into lists (name, details) select 'list ' || g, jsonb_build_object('rank', g, 'tags', jsonb_build_array('a' || g, 'b')) from generate_series(1, 10) g;
insert into todos (title, done, list_id) select 'task ' || g, g % 2 = 0, g % 10 + 1 from generate_series(1, 1000) g;
insert into notes select id, 'note ' || id from todos where id <= 20;
