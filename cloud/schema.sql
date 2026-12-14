-- ApoEditor / APOM preset sync: run once in the Supabase SQL editor.
--
-- Two tables, both protected by row-level security:
--   presets       every preset a user saves, synced across their devices;
--                 rows marked is_public can be read by anyone with the share code
--   device_state  one row per user: the preset that is active right now, so other
--                 devices can follow it
--
-- Apps use only the project's anon key plus the signed-in user's access token.
-- Never put the service_role key in an app.

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- presets
-- ---------------------------------------------------------------------------
create table if not exists public.presets (
    id          uuid primary key default gen_random_uuid(),
    user_id     uuid not null default auth.uid() references auth.users (id) on delete cascade,
    name        text not null check (length(name) between 1 and 200),
    body        text not null check (length(body) < 262144),
    device_hint text,
    is_public   boolean not null default false,
    share_code  text unique check (share_code is null or share_code ~ '^[A-Z0-9]{8}$'),
    deleted     boolean not null default false,
    created_at  timestamptz not null default now(),
    updated_at  timestamptz not null default now(),
    unique (user_id, name)
);

create index if not exists presets_user_updated on public.presets (user_id, updated_at);

create or replace function public.touch_updated_at() returns trigger
language plpgsql as $$
begin
    new.updated_at := now();
    return new;
end;
$$;

drop trigger if exists presets_touch on public.presets;
create trigger presets_touch before update on public.presets
    for each row execute function public.touch_updated_at();

alter table public.presets enable row level security;

grant select, insert, update, delete on public.presets to authenticated;
grant select on public.presets to anon;

drop policy if exists "Own presets: read" on public.presets;
create policy "Own presets: read" on public.presets
    for select to authenticated
    using ((select auth.uid()) = user_id);

drop policy if exists "Public presets: read" on public.presets;
create policy "Public presets: read" on public.presets
    for select to anon, authenticated
    using (is_public and not deleted);

drop policy if exists "Own presets: insert" on public.presets;
create policy "Own presets: insert" on public.presets
    for insert to authenticated
    with check ((select auth.uid()) = user_id);

drop policy if exists "Own presets: update" on public.presets;
create policy "Own presets: update" on public.presets
    for update to authenticated
    using ((select auth.uid()) = user_id)
    with check ((select auth.uid()) = user_id);

drop policy if exists "Own presets: delete" on public.presets;
create policy "Own presets: delete" on public.presets
    for delete to authenticated
    using ((select auth.uid()) = user_id);

-- ---------------------------------------------------------------------------
-- device_state
-- ---------------------------------------------------------------------------
create table if not exists public.device_state (
    user_id          uuid primary key default auth.uid() references auth.users (id) on delete cascade,
    active_preset_id uuid references public.presets (id) on delete set null,
    updated_by       text,
    updated_at       timestamptz not null default now()
);

drop trigger if exists device_state_touch on public.device_state;
create trigger device_state_touch before update on public.device_state
    for each row execute function public.touch_updated_at();

alter table public.device_state enable row level security;

grant select, insert, update, delete on public.device_state to authenticated;

drop policy if exists "Own device state" on public.device_state;
create policy "Own device state" on public.device_state
    for all to authenticated
    using ((select auth.uid()) = user_id)
    with check ((select auth.uid()) = user_id);
