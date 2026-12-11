create table if not exists public.carpa_inventory (
    id integer primary key check (id = 1),
    data jsonb not null default '[]'::jsonb
);

alter table public.carpa_inventory enable row level security;

revoke all on table public.carpa_inventory from anon, authenticated;
grant all on table public.carpa_inventory to service_role;
