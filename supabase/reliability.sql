-- Atomic shopping transfer. Run in the Supabase SQL editor.
-- Same name and storage collapse only when the brand or variant also matches.
-- Rows already gone from the shopping list are skipped, so a retry does not duplicate them.

create or replace function public.move_shopping_to_pantry(p_ids uuid[], p_storage text)
returns jsonb
language plpgsql
as $$
declare
  moved uuid[];
  inserted_count int := 0;
  updated_count int := 0;
begin
  if p_storage not in ('fridge', 'freezer', 'pantry') then
    raise exception 'storage must be fridge, freezer, or pantry';
  end if;

  with grouped as (
    select
      min(name) as name,
      coalesce(nullif((array_agg(quantity_label order by id))[1], ''), 'enough') as quantity_label,
      nullif(brand_variant, '') as brand_variant
    from public.shopping_list
    where id = any(p_ids)
    group by lower(name), coalesce(brand_variant, '')
  ),
  updated as (
    update public.pantry_items as pantry
    set quantity_label = grouped.quantity_label,
        updated_at = now()
    from grouped
    where lower(pantry.name) = lower(grouped.name)
      and pantry.storage = p_storage
      and coalesce(pantry.brand_variant, '') = coalesce(grouped.brand_variant, '')
    returning pantry.id
  )
  select count(*) into updated_count from updated;

  with grouped as (
    select
      min(name) as name,
      coalesce(nullif((array_agg(quantity_label order by id))[1], ''), 'enough') as quantity_label,
      nullif(brand_variant, '') as brand_variant
    from public.shopping_list
    where id = any(p_ids)
    group by lower(name), coalesce(brand_variant, '')
  ),
  inserted as (
    insert into public.pantry_items (name, quantity_label, storage, brand_variant, is_staple, use_soon)
    select grouped.name, grouped.quantity_label, p_storage, grouped.brand_variant, false, false
    from grouped
    where not exists (
      select 1 from public.pantry_items pantry
      where lower(pantry.name) = lower(grouped.name)
        and pantry.storage = p_storage
        and coalesce(pantry.brand_variant, '') = coalesce(grouped.brand_variant, '')
    )
    returning id
  )
  select count(*) into inserted_count from inserted;

  with removed as (
    delete from public.shopping_list
    where id = any(p_ids)
    returning id
  )
  select coalesce(array_agg(id), array[]::uuid[]) into moved from removed;

  return jsonb_build_object(
    'moved_item_ids', moved,
    'inserted_count', inserted_count,
    'updated_count', updated_count,
    'storage', p_storage
  );
end;
$$;
