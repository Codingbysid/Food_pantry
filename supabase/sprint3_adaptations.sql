create table public.recipe_adaptations (
  id uuid primary key default uuid_generate_v4(),
  parent_recipe_id uuid not null references public.recipes(id) on delete cascade,
  adapted_title text not null,
  prompt_context text not null,
  servings int,
  prep_time_minutes int,
  -- Stores the full structured diff (ingredient_changes, step_changes, impact_summary, warnings)
  diff_payload jsonb not null default '{}'::jsonb,
  -- Full ready-to-cook adapted lists so the user can cook directly from this version
  adapted_ingredients jsonb not null default '[]'::jsonb,
  adapted_steps jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now()
);

create index idx_adaptations_parent on public.recipe_adaptations(parent_recipe_id);
