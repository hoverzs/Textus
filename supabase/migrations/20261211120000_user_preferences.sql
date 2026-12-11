-- 2026-12-11 — fiókszintű felhasználói preferenciák (első lakó: saját
-- homiletikai modellek + alapértelmezett vázlatmodell).
--
-- ===========================================================================
-- AZONOSÍTÁSI MODELL — miért `owner_sub`, és mire való az `auth_user_id`
-- ===========================================================================
-- A Textus Google-bejelentkezése a Streamlit natív `st.login()` OIDC-
-- folyamata; NEM hoz létre Supabase Auth munkamenetet, ezért `auth.uid()`
-- ma üres (ld. 20260913120000_illustration_corpus_layer.sql „AUTH MODEL”).
-- A `projects` táblához hasonlóan a sor kulcsa a Google `sub` azonosító
-- (`st.user["sub"]`), amelyet a szerveroldali Python-kód egy már
-- hitelesített Streamlit-munkamenetből vesz — sosem űrlapmezőből.
--
-- Hozzáférés (szerver-bizalmi modell, mint az illusztrációs írási útvonal):
--   * a táblán RLS bekapcsolva; `anon` és `authenticated` szerepnek NINCS
--     táblajoga;
--   * a két szűk SECURITY DEFINER függvényt (egyetlen `owner_sub` sor
--     olvasása / írása) KIZÁRÓLAG a `service_role` futtathatja. A függvények
--     a paraméterül kapott `owner_sub`-ot nem ellenőrzik, ezért anon/
--     authenticated számára nem érhetők el (a Supabase alapértelmezett
--     jogai ezeknek a szerepeknek közvetlenül is adnak EXECUTE-ot — ezért
--     mindhárom címzettől külön visszavonjuk);
--   * a hívó kizárólag a szerveroldali `user_preferences_storage.py`, saját,
--     elkülönített service_role klienssel (`[supabase].service_key`), és az
--     `owner_sub`-ot csak a hitelesített Streamlit-munkamenetből veszi.
--
-- Előre bekészített, valódi felhasználói RLS (későbbi Supabase Auth híd):
--   * `auth_user_id` (nullable) → `auth.users.id`; ha egyszer a Google ID
--     tokennel Supabase-munkamenet is létrejön (`signInWithIdToken`), a
--     lenti `authenticated` szabályok már csak a SAJÁT sort engedik
--     (`auth_user_id = auth.uid()`). Amíg a híd nincs kész, az oszlop
--     NULL, így ezek a szabályok egy sorra sem illeszkednek.
--
-- Bővíthetőség: a `preferences` egyetlen JSON-objektum, névterekkel
-- (pl. {"outline": {...}}); új preferenciához nem kell séma-módosítás.
-- A `schema_version` az alkalmazásoldali migrációhoz, a `revision` az
-- optimista zároláshoz kell (két lap ne írja felül csendben egymást).
-- ===========================================================================

create table if not exists public.user_preferences (
    owner_sub       text primary key
                    check (char_length(btrim(owner_sub)) between 1 and 255),
    auth_user_id    uuid unique references auth.users (id) on delete cascade,
    preferences     jsonb not null default '{}'::jsonb
                    check (jsonb_typeof(preferences) = 'object')
                    check (pg_column_size(preferences) <= 262144),
    schema_version  integer not null default 1 check (schema_version >= 1),
    revision        integer not null default 1 check (revision >= 1),
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now()
);

comment on table public.user_preferences is
    'Fiókszintű (nem projekt-) preferenciák. Kulcs: Google OIDC sub (st.user["sub"]). '
    'Első névtér: preferences.outline = {templates:[{id,name,titles[]}], default_model}. '
    'Hozzáférés: get_/save_user_preferences RPC (szerver-bizalom); auth_user_id a későbbi Supabase Auth hídhoz.';
comment on column public.user_preferences.revision is
    'Optimista zárolás: minden sikeres mentés pontosan 1-gyel növeli; elavult revízióval írt mentés nem illeszkedik, az alkalmazás újraolvas.';

-- ---------------------------------------------------------------------------
-- RLS: alapból minden tiltva; csak a (jövőbeli) saját Supabase-felhasználó.
-- ---------------------------------------------------------------------------
alter table public.user_preferences enable row level security;

revoke all on table public.user_preferences from public, anon, authenticated;
-- Az `authenticated` szabályok a későbbi Supabase Auth hídhoz készültek;
-- táblajogot csak az a (külön) migráció ad majd. Most egyik sem él.

drop policy if exists user_preferences_select_own on public.user_preferences;
create policy user_preferences_select_own on public.user_preferences
    for select to authenticated
    using (auth_user_id is not null and auth_user_id = (select auth.uid()));

drop policy if exists user_preferences_insert_own on public.user_preferences;
create policy user_preferences_insert_own on public.user_preferences
    for insert to authenticated
    with check (auth_user_id is not null and auth_user_id = (select auth.uid()));

drop policy if exists user_preferences_update_own on public.user_preferences;
create policy user_preferences_update_own on public.user_preferences
    for update to authenticated
    using (auth_user_id is not null and auth_user_id = (select auth.uid()))
    with check (auth_user_id is not null and auth_user_id = (select auth.uid()));

drop policy if exists user_preferences_delete_own on public.user_preferences;
create policy user_preferences_delete_own on public.user_preferences
    for delete to authenticated
    using (auth_user_id is not null and auth_user_id = (select auth.uid()));

-- ---------------------------------------------------------------------------
-- Szűk szerveroldali hozzáférés (mai modell): egy sor olvasása / írása.
-- ---------------------------------------------------------------------------
create or replace function public.get_user_preferences(p_owner_sub text)
returns table (preferences jsonb, revision integer, schema_version integer)
language sql
stable
security definer
set search_path = ''
as $$
    select up.preferences, up.revision, up.schema_version
    from public.user_preferences as up
    where up.owner_sub = btrim(p_owner_sub)
      and char_length(btrim(p_owner_sub)) between 1 and 255;
$$;

-- p_expected_revision: 0 = még nincs sor (első mentés); egyébként az utoljára
-- olvasott revízió. Eredmény: ok=true + új revízió, vagy ok=false + a
-- jelenlegi (frissebb) állapot, amelyre az alkalmazás újra alkalmazza a műveletet.
create or replace function public.save_user_preferences(
    p_owner_sub text,
    p_preferences jsonb,
    p_expected_revision integer,
    p_schema_version integer default 1
)
returns table (ok boolean, preferences jsonb, revision integer)
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
    v_sub text := btrim(coalesce(p_owner_sub, ''));
begin
    if char_length(v_sub) not between 1 and 255 then
        raise exception 'invalid owner_sub' using errcode = '22023';
    end if;
    if p_preferences is null or jsonb_typeof(p_preferences) <> 'object' then
        raise exception 'preferences must be a JSON object' using errcode = '22023';
    end if;

    if coalesce(p_expected_revision, 0) = 0 then
        insert into public.user_preferences as up (owner_sub, preferences, schema_version)
        values (v_sub, p_preferences, greatest(coalesce(p_schema_version, 1), 1))
        on conflict (owner_sub) do nothing;
        if found then
            return query select true, p_preferences, 1;
            return;
        end if;
    else
        update public.user_preferences as up
           set preferences = p_preferences,
               schema_version = greatest(coalesce(p_schema_version, 1), 1),
               revision = up.revision + 1,
               updated_at = now()
         where up.owner_sub = v_sub
           and up.revision = p_expected_revision;
        if found then
            return query select true, p_preferences, p_expected_revision + 1;
            return;
        end if;
    end if;

    -- Ütközés (másik lap/eszköz közben mentett) vagy nem létező sor.
    return query
        select false, up.preferences, up.revision
        from public.user_preferences as up
        where up.owner_sub = v_sub;
end;
$$;

revoke all on function public.get_user_preferences(text) from public, anon, authenticated;
revoke all on function public.save_user_preferences(text, jsonb, integer, integer) from public, anon, authenticated;
grant execute on function public.get_user_preferences(text) to service_role;
grant execute on function public.save_user_preferences(text, jsonb, integer, integer) to service_role;

-- Visszaállítás (csak ha a funkciót visszavonjuk; a tábla adatait törli):
--   drop function if exists public.save_user_preferences(text, jsonb, integer, integer);
--   drop function if exists public.get_user_preferences(text);
--   drop table if exists public.user_preferences;
