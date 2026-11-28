-- Ownership for a multi-user beta. Do not run the commented backfill until
-- you have the account UUID that should keep the existing single-user rows.
-- Rows with a null user_id stay unowned. This script does not assign or delete them.

alter table public.recipes
  add column if not exists user_id uuid references auth.users(id) on delete cascade;
alter table public.pantry_items
  add column if not exists user_id uuid references auth.users(id) on delete cascade;
alter table public.shopping_list
  add column if not exists user_id uuid references auth.users(id) on delete cascade;
alter table public.recipe_adaptations
  add column if not exists user_id uuid references auth.users(id) on delete cascade;
alter table public.user_profile
  add column if not exists user_id uuid references auth.users(id) on delete cascade;

-- update public.recipes set user_id = '<YOUR_USER_UUID>' where user_id is null;
-- update public.pantry_items set user_id = '<YOUR_USER_UUID>' where user_id is null;
-- update public.shopping_list set user_id = '<YOUR_USER_UUID>' where user_id is null;
-- update public.recipe_adaptations set user_id = '<YOUR_USER_UUID>' where user_id is null;
-- update public.user_profile set user_id = '<YOUR_USER_UUID>' where user_id is null;

create index if not exists idx_recipes_user_id on public.recipes(user_id);
create index if not exists idx_pantry_user_id on public.pantry_items(user_id);
create index if not exists idx_shopping_user_id on public.shopping_list(user_id);
create index if not exists idx_adaptations_user_id on public.recipe_adaptations(user_id);
create unique index if not exists idx_profile_user_id on public.user_profile(user_id);

alter table public.recipes enable row level security;
alter table public.pantry_items enable row level security;
alter table public.shopping_list enable row level security;
alter table public.recipe_adaptations enable row level security;
alter table public.user_profile enable row level security;

drop policy if exists "Users manage own recipes" on public.recipes;
drop policy if exists "Users manage own pantry items" on public.pantry_items;
drop policy if exists "Users manage own shopping list" on public.shopping_list;
drop policy if exists "Users manage own adaptations" on public.recipe_adaptations;
drop policy if exists "Users manage own profile" on public.user_profile;

create policy "Users manage own recipes"
  on public.recipes for all
  using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy "Users manage own pantry items"
  on public.pantry_items for all
  using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy "Users manage own shopping list"
  on public.shopping_list for all
  using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy "Users manage own adaptations"
  on public.recipe_adaptations for all
  using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy "Users manage own profile"
  on public.user_profile for all
  using (auth.uid() = user_id) with check (auth.uid() = user_id);
