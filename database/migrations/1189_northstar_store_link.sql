-- 1189_northstar_store_link.sql   (storeops + public schema; index §CORE-127)
--
-- OWNER CHOICE 2027-01-02: "Live link, both ways" between MetricsPro and the Northstar Field DM app
-- (repo northstar-family, its own Supabase project). APPLIED to production the same day.
--
--   public.northstar_store_feed(key)        READ-ONLY. Companies and stores: names, codes, addresses,
--                                           markets, open/closed, pin. No sales, pay, people, settings.
--   public.northstar_store_pins(key, pins)  Writes ONLY a store's pin, and only where the store has none
--                                           or its pin came from Northstar. A pin set here always wins.
--
-- Both are keyed. Only the key's SHA-256 is stored, it is NOT in this file, and with no row in
-- storeops.northstar_feed_key both refuse every call. The key itself lives in the other project's Vault:
--   insert into storeops.northstar_feed_key(key_hash) values ('<sha-256 hex of the key>');
--
-- EFFECT ON THE CLOCK (mig 1112, index §STOREOPS-04): a pinned store can produce an off-site verdict
-- on a punch. Northstar sends only pins a manager confirmed. No punch is ever refused.
--
-- REVERT:
--   drop function if exists public.northstar_store_feed(text);
--   drop function if exists public.northstar_store_pins(text, jsonb);
--   drop table if exists storeops.northstar_feed_key;
--   update storeops.stores set geo_lat = null, geo_lng = null, geo_pin_source = null, geo_pinned_at = null,
--     geo_pinned_by = null where geo_pin_source = 'northstar';

create table if not exists storeops.northstar_feed_key (
  only_row   boolean primary key default true check (only_row),
  key_hash   text not null check (key_hash ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now()
);
alter table storeops.northstar_feed_key enable row level security;
revoke all on storeops.northstar_feed_key from public, anon, authenticated;
grant select, insert, update, delete on storeops.northstar_feed_key to service_role;

create or replace function public.northstar_store_feed(p_key text)
returns jsonb language plpgsql stable security definer set search_path = pg_catalog, pg_temp as $$
begin
  if p_key is null or not exists (
    select 1 from storeops.northstar_feed_key
    where key_hash = encode(sha256(convert_to(p_key, 'UTF8')), 'hex')) then
    raise exception 'wrong key' using errcode = '42501';
  end if;
  return jsonb_build_object('companies', (
    select coalesce(jsonb_agg(jsonb_build_object('id', t.org_id, 'name', t.name, 'active', t.is_active, 'stores', (
      select coalesce(jsonb_agg(jsonb_build_object(
        'id', s.entity_id, 'code', s.store_code, 'address', s.address, 'market', s.market,
        'active', coalesce(s.is_active, true), 'agent', coalesce(s.is_agent, false), 'timezone', s.timezone,
        'lat', s.geo_lat, 'lon', s.geo_lng) order by s.store_code), '[]')
      from storeops.stores s where s.org_id = t.org_id)) order by t.name), '[]')
    from storeops.tenants t));
end $$;
revoke all on function public.northstar_store_feed(text) from public, authenticated;
grant execute on function public.northstar_store_feed(text) to anon;

create or replace function public.northstar_store_pins(p_key text, p_pins jsonb)
returns int language plpgsql volatile security definer set search_path = pg_catalog, pg_temp as $$
declare n int;
begin
  if p_key is null or not exists (
    select 1 from storeops.northstar_feed_key
    where key_hash = encode(sha256(convert_to(p_key, 'UTF8')), 'hex')) then
    raise exception 'wrong key' using errcode = '42501';
  end if;
  if jsonb_typeof(p_pins) is distinct from 'array' or jsonb_array_length(p_pins) > 1000 then
    raise exception 'bad pins' using errcode = '22023';
  end if;
  update storeops.stores s
  set geo_lat = p.lat, geo_lng = p.lon, geo_pin_source = 'northstar', geo_pinned_at = now(), geo_pinned_by = 'Northstar Field'
  from jsonb_to_recordset(p_pins) as p(id uuid, lat numeric, lon numeric)
  where s.entity_id = p.id and p.lat between -90 and 90 and p.lon between -180 and 180
    and (s.geo_lat is null or s.geo_pin_source = 'northstar');
  get diagnostics n = row_count;
  return n;
end $$;
revoke all on function public.northstar_store_pins(text, jsonb) from public, authenticated;
grant execute on function public.northstar_store_pins(text, jsonb) to anon;

notify pgrst, 'reload schema';
