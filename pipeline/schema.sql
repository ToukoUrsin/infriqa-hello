create table ja_product (drug_code text primary key, generic_name text, unit_size text, mrp real, units real, unit text,
  group_name text, form text, release text, salts text, match_key text);
create index ja_key on ja_product(match_key);
create table brand (id integer primary key, name text, manufacturer text, price real, pack_label text, units real, unit text,
  form text, release text, salts text, composition_complete integer, discontinued integer, match_key text, ja_code text, near_code text);
create index brand_key on brand(match_key);
create virtual table brand_fts using fts5(name, tokenize='unicode61 remove_diacritics 2', prefix='2 3 4');
create table meta (k text primary key, v text);
