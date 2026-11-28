create extension if not exists "uuid-ossp";

create table public.recipes (
  id uuid primary key default uuid_generate_v4(),
  source_url text,
  creator_handle text,
  title text not null,
  prep_time_minutes int,
  servings int,
  -- JSONB array: [{ "name": str, "quantity": str|null, "unit": str|null, "role": "core"|"flexible"|"garnish" }]
  ingredients jsonb not null default '[]'::jsonb,
  -- JSONB array: [{ "step_number": int, "instruction": str, "timing_minutes": int|null }]
  steps jsonb not null default '[]'::jsonb,
  tags text[] not null default '{}',
  extraction_status text not null check (extraction_status in ('complete', 'needs_review')) default 'needs_review',
  missing_fields text[] not null default '{}',
  raw_caption text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.user_profile (
  id uuid primary key default uuid_generate_v4(),
  dietary_rules text[] not null default '{}',
  allergies text[] not null default '{}',
  custom_categories text[] not null default array['High protein', 'Quick dinners', 'Indian', 'Want to try'],
  created_at timestamptz not null default now()
);
