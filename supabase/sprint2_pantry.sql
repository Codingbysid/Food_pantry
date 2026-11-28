create table public.pantry_items (
  id uuid primary key default uuid_generate_v4(),
  name text not null,
  -- Optional: exact amount ("500g", "2 cartons") OR lightweight status ("enough", "low")
  quantity_label text default 'enough',
  storage text not null check (storage in ('fridge', 'freezer', 'pantry')) default 'pantry',
  brand_variant text, -- Optional: e.g. "unsweetened almond", "salted"
  is_staple boolean not null default false,
  use_soon boolean not null default false,
  expiry_date date, -- Optional, user-confirmed only
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.shopping_list (
  id uuid primary key default uuid_generate_v4(),
  name text not null,
  quantity_label text,
  source_recipe_id uuid references public.recipes(id) on delete set null,
  checked boolean not null default false,
  created_at timestamptz not null default now()
);

create index idx_pantry_storage on public.pantry_items(storage);
create index idx_pantry_use_soon on public.pantry_items(use_soon) where use_soon = true;
