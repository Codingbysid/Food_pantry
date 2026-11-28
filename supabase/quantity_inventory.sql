-- Optional exact quantities, atomic pantry events, and safe shopping transfers.
-- Run this in the Supabase SQL editor after the earlier migrations. It is safe to run again.
--
-- Existing quantity_label text is kept. Only unambiguous labels such as "500 g", "1.5L"
-- or "6 eggs" become numbers. "enough", "low", "out" stay approximate and are never turned
-- into an amount. Anything else keeps its text and is flagged for the cook to review.

create extension if not exists "uuid-ossp";

-- ---------------------------------------------------------------------------
-- Columns
-- ---------------------------------------------------------------------------

alter table public.pantry_items
  add column if not exists user_id uuid;

alter table public.shopping_list
  add column if not exists user_id uuid;

alter table public.pantry_items
  add column if not exists tracking_mode text not null default 'approximate',
  add column if not exists quantity numeric,
  add column if not exists unit text,
  add column if not exists stock_status text not null default 'unknown',
  add column if not exists low_stock_threshold numeric,
  add column if not exists low_stock_unit text,
  add column if not exists package_count numeric,
  add column if not exists package_size numeric,
  add column if not exists package_unit text,
  add column if not exists quantity_needs_review boolean not null default false,
  add column if not exists version integer not null default 1;

alter table public.shopping_list
  add column if not exists tracking_mode text not null default 'approximate',
  add column if not exists quantity numeric,
  add column if not exists unit text,
  add column if not exists required_quantity numeric,
  add column if not exists required_unit text,
  add column if not exists purchase_quantity numeric,
  add column if not exists purchase_unit text,
  add column if not exists brand_variant text,
  add column if not exists storage text,
  add column if not exists expiry_date date,
  add column if not exists requirement_key text,
  add column if not exists recipe_servings integer,
  add column if not exists stock_status text;

create table if not exists public.inventory_events (
  id uuid primary key default uuid_generate_v4(),
  user_id uuid,
  idempotency_key text not null unique,
  event_type text not null,
  compensates_event_id uuid references public.inventory_events(id),
  status text not null default 'applied',
  payload jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Constraints
-- ---------------------------------------------------------------------------

alter table public.pantry_items drop constraint if exists pantry_tracking_mode_check;
alter table public.pantry_items
  add constraint pantry_tracking_mode_check check (tracking_mode in ('exact', 'approximate'));

alter table public.pantry_items drop constraint if exists pantry_unit_check;
alter table public.pantry_items
  add constraint pantry_unit_check check (unit is null or unit in ('g', 'kg', 'ml', 'L', 'count'));

alter table public.pantry_items drop constraint if exists pantry_stock_status_check;
alter table public.pantry_items
  add constraint pantry_stock_status_check check (stock_status in ('enough', 'low', 'out', 'unknown'));

alter table public.pantry_items drop constraint if exists pantry_quantity_nonnegative;
alter table public.pantry_items
  add constraint pantry_quantity_nonnegative check (quantity is null or quantity >= 0);

alter table public.pantry_items drop constraint if exists pantry_exact_quantity;
alter table public.pantry_items
  add constraint pantry_exact_quantity check (
    tracking_mode <> 'exact' or (quantity is not null and unit is not null)
  );

alter table public.pantry_items drop constraint if exists pantry_approximate_no_quantity;
alter table public.pantry_items
  add constraint pantry_approximate_no_quantity check (
    tracking_mode <> 'approximate' or quantity is null
  );

alter table public.pantry_items drop constraint if exists pantry_threshold_nonnegative;
alter table public.pantry_items
  add constraint pantry_threshold_nonnegative check (low_stock_threshold is null or low_stock_threshold >= 0);

alter table public.pantry_items drop constraint if exists pantry_threshold_unit_check;
alter table public.pantry_items
  add constraint pantry_threshold_unit_check check (low_stock_unit is null or low_stock_unit in ('g', 'kg', 'ml', 'L', 'count'));

alter table public.pantry_items drop constraint if exists pantry_package_nonnegative;
alter table public.pantry_items
  add constraint pantry_package_nonnegative check (
    (package_count is null or package_count >= 0)
    and (package_size is null or package_size >= 0)
  );

alter table public.shopping_list drop constraint if exists shopping_quantities_check;
alter table public.shopping_list
  add constraint shopping_quantities_check check (
    (quantity is null or quantity >= 0)
    and (required_quantity is null or required_quantity >= 0)
    and (purchase_quantity is null or purchase_quantity >= 0)
    and (unit is null or unit in ('g', 'kg', 'ml', 'L', 'count'))
    and (required_unit is null or required_unit in ('g', 'kg', 'ml', 'L', 'count'))
    and (purchase_unit is null or purchase_unit in ('g', 'kg', 'ml', 'L', 'count'))
    and (storage is null or storage in ('fridge', 'freezer', 'pantry'))
  );

alter table public.inventory_events drop constraint if exists inventory_events_event_type_check;
alter table public.inventory_events
  add constraint inventory_events_event_type_check check (
    event_type in ('cook_deduct', 'cook_undo', 'restock', 'adjustment', 'purchase', 'add_stock', 'set_remaining', 'mark_out')
  );

alter table public.inventory_events drop constraint if exists inventory_events_status_check;
alter table public.inventory_events
  add constraint inventory_events_status_check check (status in ('applied', 'rejected'));

-- ---------------------------------------------------------------------------
-- Backfill legacy labels. Guards keep a second run from touching edited rows.
-- ---------------------------------------------------------------------------

-- Status words stay approximate.
update public.pantry_items
set stock_status = lower(trim(quantity_label)),
    quantity_needs_review = false
where tracking_mode = 'approximate'
  and quantity is null
  and stock_status = 'unknown'
  and lower(trim(coalesce(quantity_label, ''))) in ('enough', 'low', 'out');

-- 500 g, 1.5 L, 250ml, 2 kg.
update public.pantry_items
set tracking_mode = 'exact',
    quantity = (regexp_match(lower(replace(trim(quantity_label), ' ', '')), '^([0-9]+(?:\.[0-9]+)?)(g|kg|ml|l)$'))[1]::numeric,
    unit = case (regexp_match(lower(replace(trim(quantity_label), ' ', '')), '^([0-9]+(?:\.[0-9]+)?)(g|kg|ml|l)$'))[2]
      when 'l' then 'L'
      else (regexp_match(lower(replace(trim(quantity_label), ' ', '')), '^([0-9]+(?:\.[0-9]+)?)(g|kg|ml|l)$'))[2]
    end,
    stock_status = case
      when (regexp_match(lower(replace(trim(quantity_label), ' ', '')), '^([0-9]+(?:\.[0-9]+)?)(g|kg|ml|l)$'))[1]::numeric = 0 then 'out'
      else 'enough'
    end,
    quantity_needs_review = false
where tracking_mode = 'approximate'
  and quantity is null
  and quantity_label ~* '^\s*[0-9]+(\.[0-9]+)?\s*(g|kg|ml|l)\s*$';

-- 6 eggs or 2 cloves. The number is a count, not a weight.
update public.pantry_items
set tracking_mode = 'exact',
    quantity = (regexp_match(lower(trim(quantity_label)), '^([0-9]+(?:\.[0-9]+)?)\s+(eggs?|cloves?)$'))[1]::numeric,
    unit = 'count',
    stock_status = case
      when (regexp_match(lower(trim(quantity_label)), '^([0-9]+(?:\.[0-9]+)?)\s+(eggs?|cloves?)$'))[1]::numeric = 0 then 'out'
      else 'enough'
    end,
    quantity_needs_review = false
where tracking_mode = 'approximate'
  and quantity is null
  and quantity_label ~* '^\s*[0-9]+(\.[0-9]+)?\s+(eggs?|cloves?)\s*$';

-- Anything else keeps its original text and waits for the cook to review it.
update public.pantry_items
set stock_status = 'unknown',
    quantity_needs_review = true
where tracking_mode = 'approximate'
  and quantity is null
  and stock_status = 'unknown'
  and lower(trim(coalesce(quantity_label, ''))) not in ('enough', 'low', 'out', '');

-- ---------------------------------------------------------------------------
-- Indexes
-- ---------------------------------------------------------------------------

create index if not exists idx_inventory_events_user on public.inventory_events(user_id, created_at desc);
create index if not exists idx_inventory_events_compensates on public.inventory_events(compensates_event_id);
create unique index if not exists idx_inventory_events_one_undo
  on public.inventory_events(compensates_event_id)
  where compensates_event_id is not null and status = 'applied';
drop index if exists public.idx_shopping_requirement_key;
create unique index if not exists idx_shopping_requirement_key
  on public.shopping_list(requirement_key)
  where requirement_key is not null;

-- ---------------------------------------------------------------------------
-- Row version. Every update bumps it, so a stale review can be detected.
-- ---------------------------------------------------------------------------

create or replace function public.pantry_items_touch()
returns trigger
language plpgsql
as $$
begin
  if tg_op = 'UPDATE' then
    new.version := coalesce(old.version, 0) + 1;
    new.updated_at := now();
  end if;
  -- Older code paths only write quantity_label. Keep the status in step for approximate rows.
  if new.tracking_mode = 'approximate'
     and lower(trim(coalesce(new.quantity_label, ''))) in ('enough', 'low', 'out')
     and (tg_op = 'INSERT' and new.stock_status = 'unknown'
          or tg_op = 'UPDATE' and new.quantity_label is distinct from old.quantity_label
             and new.stock_status is not distinct from old.stock_status) then
    new.stock_status := lower(trim(new.quantity_label));
  end if;
  return new;
end;
$$;

drop trigger if exists pantry_items_touch on public.pantry_items;
create trigger pantry_items_touch
  before insert or update on public.pantry_items
  for each row execute function public.pantry_items_touch();

-- ---------------------------------------------------------------------------
-- Unit helpers. Mass and volume convert only inside their own family.
-- ---------------------------------------------------------------------------

create or replace function public.qty_family(p_unit text)
returns text language sql immutable as $$
  select case p_unit
    when 'g' then 'mass' when 'kg' then 'mass'
    when 'ml' then 'volume' when 'L' then 'volume'
    when 'count' then 'count'
  end
$$;

create or replace function public.qty_factor(p_unit text)
returns numeric language sql immutable as $$
  select case p_unit
    when 'g' then 1 when 'kg' then 1000
    when 'ml' then 1 when 'L' then 1000
    when 'count' then 1
  end::numeric
$$;

create or replace function public.qty_unit_for(p_base numeric, p_family text)
returns text language sql immutable as $$
  select case p_family
    when 'mass' then case when p_base >= 1000 then 'kg' else 'g' end
    when 'volume' then case when p_base >= 1000 then 'L' else 'ml' end
    else 'count'
  end
$$;

create or replace function public.qty_amount_for(p_base numeric, p_family text)
returns numeric language sql immutable as $$
  select trim_scale(round(p_base / public.qty_factor(public.qty_unit_for(p_base, p_family)), 6))
$$;

create or replace function public.qty_status(
  p_base numeric, p_family text, p_threshold numeric, p_threshold_unit text, p_prev text
)
returns text language sql immutable as $$
  select case
    when p_base = 0 then 'out'
    when p_threshold is not null and public.qty_family(p_threshold_unit) = p_family then
      case when p_base <= p_threshold * public.qty_factor(p_threshold_unit) then 'low' else 'enough' end
    when p_prev in ('enough', 'low') then p_prev
    else 'enough'
  end
$$;

create or replace function public.pantry_snapshot(p_row public.pantry_items)
returns jsonb language sql immutable as $$
  select jsonb_build_object(
    'tracking_mode', p_row.tracking_mode,
    'quantity', p_row.quantity,
    'unit', p_row.unit,
    'stock_status', p_row.stock_status,
    'quantity_label', p_row.quantity_label
  )
$$;

-- Writes one exact balance (in base units) back to a row.
create or replace function public.pantry_write_exact(
  p_id uuid, p_base numeric, p_family text, p_prev_status text
)
returns public.pantry_items
language plpgsql
as $$
declare
  v_row public.pantry_items;
  v_amount numeric := public.qty_amount_for(p_base, p_family);
  v_unit text := public.qty_unit_for(p_base, p_family);
begin
  update public.pantry_items p
  set tracking_mode = 'exact',
      quantity = v_amount,
      unit = v_unit,
      stock_status = public.qty_status(p_base, p_family, p.low_stock_threshold, p.low_stock_unit, p_prev_status),
      quantity_label = v_amount::text || ' ' || v_unit,
      quantity_needs_review = false
  where p.id = p_id
  returning * into v_row;
  return v_row;
end;
$$;

-- ---------------------------------------------------------------------------
-- inventory_apply: every line or none, once per idempotency key.
--
-- p_lines: [{ pantry_item_id, op, quantity?, unit?, status?, expected_version?, skip? }]
--   op = deduct | add | set | status | mark_out | unchanged
-- Returns { status: applied | already_applied | conflict, event_id, conflicts, items }.
-- ---------------------------------------------------------------------------

create or replace function public.inventory_apply(
  p_user_id uuid, p_key text, p_type text, p_lines jsonb
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_ids uuid[];
  v_existing public.inventory_events;
  v_event uuid;
  v_line jsonb;
  v_row public.pantry_items;
  v_after public.pantry_items;
  v_op text;
  v_unit text;
  v_family text;
  v_amount numeric;
  v_cur numeric;
  v_new numeric;
  v_status text;
  v_conflicts jsonb := '[]'::jsonb;
  v_deltas jsonb := '[]'::jsonb;
  v_items jsonb := '[]'::jsonb;
  v_item_id uuid;
begin
  if coalesce(trim(p_key), '') = '' then
    raise exception 'A pantry update needs an idempotency key.' using errcode = '22023';
  end if;
  if p_type not in ('cook_deduct', 'add_stock', 'set_remaining', 'mark_out', 'adjustment', 'restock') then
    raise exception 'Unknown pantry update type %.', p_type using errcode = '22023';
  end if;

  -- Lock every touched row in a stable order. A concurrent update waits here,
  -- then sees the committed balance, so stock cannot be spent twice.
  select array_agg(distinct (l->>'pantry_item_id')::uuid order by (l->>'pantry_item_id')::uuid)
  into v_ids
  from jsonb_array_elements(coalesce(p_lines, '[]'::jsonb)) l
  where not coalesce((l->>'skip')::boolean, false)
    and coalesce(l->>'op', '') <> 'unchanged'
    and coalesce(l->>'pantry_item_id', '') <> '';
  perform 1 from public.pantry_items where id = any(coalesce(v_ids, '{}'::uuid[])) order by id for update;

  select * into v_existing from public.inventory_events where idempotency_key = p_key;
  if found then
    if v_existing.user_id is distinct from p_user_id then
      raise exception 'That pantry update cannot be replayed.' using errcode = '42501';
    end if;
    return jsonb_build_object('status', 'already_applied', 'event_id', v_existing.id, 'conflicts', '[]'::jsonb, 'items', '[]'::jsonb);
  end if;

  begin
    insert into public.inventory_events (user_id, idempotency_key, event_type, status)
    values (p_user_id, p_key, p_type, 'applied')
    returning id into v_event;

    for v_line in select * from jsonb_array_elements(coalesce(p_lines, '[]'::jsonb)) loop
      v_op := coalesce(v_line->>'op', 'unchanged');
      if coalesce((v_line->>'skip')::boolean, false) or v_op = 'unchanged' then
        continue;
      end if;
      v_item_id := nullif(v_line->>'pantry_item_id', '')::uuid;
      select * into v_row from public.pantry_items where id = v_item_id;
      if not found or v_row.user_id is distinct from p_user_id then
        v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id, 'reason', 'That pantry item is not available.');
        continue;
      end if;
      if v_line ? 'expected_version' and (v_line->>'expected_version') is not null
         and (v_line->>'expected_version')::int <> v_row.version then
        v_conflicts := v_conflicts || jsonb_build_object(
          'pantry_item_id', v_item_id, 'name', v_row.name,
          'reason', v_row.name || ' changed since you reviewed it. Check the amount and confirm again.',
          'current', public.pantry_snapshot(v_row), 'version', v_row.version);
        continue;
      end if;

      if v_op in ('deduct', 'add') then
        v_unit := v_line->>'unit';
        v_family := public.qty_family(v_unit);
        v_amount := nullif(v_line->>'quantity', '')::numeric;
        if v_row.tracking_mode <> 'exact' or v_row.quantity is null then
          v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id, 'name', v_row.name,
            'reason', v_row.name || ' is not tracked with a number. Set the remaining amount instead.');
          continue;
        end if;
        if v_family is null or v_amount is null or v_amount < 0 then
          v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id, 'name', v_row.name,
            'reason', 'Enter an amount in g, kg, ml, L or count for ' || v_row.name || '.');
          continue;
        end if;
        if v_family <> public.qty_family(v_row.unit) then
          v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id, 'name', v_row.name,
            'reason', v_row.name || ' is stored in ' || v_row.unit || ', which is a different kind of measure from ' || v_unit || '. Confirm the amount in ' || v_row.unit || '.');
          continue;
        end if;
        v_cur := v_row.quantity * public.qty_factor(v_row.unit);
        v_new := case when v_op = 'add' then v_cur + v_amount * public.qty_factor(v_unit)
                      else v_cur - v_amount * public.qty_factor(v_unit) end;
        if v_new < 0 then
          v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id, 'name', v_row.name,
            'reason', 'Only ' || trim_scale(v_row.quantity)::text || ' ' || v_row.unit || ' of ' || v_row.name || ' is on hand. That uses more, so nothing was changed.',
            'current', public.pantry_snapshot(v_row), 'version', v_row.version);
          continue;
        end if;
        v_after := public.pantry_write_exact(v_item_id, v_new, v_family,
          case when v_op = 'add' then 'enough' else v_row.stock_status end);
        v_deltas := v_deltas || jsonb_build_object(
          'pantry_item_id', v_item_id, 'name', v_row.name, 'op', v_op, 'family', v_family,
          'base', v_amount * public.qty_factor(v_unit), 'quantity', v_amount, 'unit', v_unit,
          'before', public.pantry_snapshot(v_row), 'after', public.pantry_snapshot(v_after));

      elsif v_op = 'set' then
        v_unit := v_line->>'unit';
        v_family := public.qty_family(v_unit);
        v_amount := nullif(v_line->>'quantity', '')::numeric;
        if v_family is null or v_amount is null or v_amount < 0 then
          v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id, 'name', v_row.name,
            'reason', 'Enter an amount in g, kg, ml, L or count for ' || v_row.name || '.');
          continue;
        end if;
        v_after := public.pantry_write_exact(v_item_id, v_amount * public.qty_factor(v_unit), v_family,
          case when v_line->>'status' in ('enough', 'low') then v_line->>'status' else 'enough' end);
        v_deltas := v_deltas || jsonb_build_object(
          'pantry_item_id', v_item_id, 'name', v_row.name, 'op', 'set',
          'before', public.pantry_snapshot(v_row), 'after', public.pantry_snapshot(v_after));

      elsif v_op in ('status', 'mark_out') then
        v_status := case when v_op = 'mark_out' then 'out' else v_line->>'status' end;
        if v_status not in ('enough', 'low', 'out') then
          v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id, 'name', v_row.name,
            'reason', 'Choose enough, low or out for ' || v_row.name || '.');
          continue;
        end if;
        if v_row.tracking_mode = 'exact' then
          if v_status = 'out' then
            update public.pantry_items set quantity = 0, stock_status = 'out',
              quantity_label = '0 ' || unit, quantity_needs_review = false
            where id = v_item_id returning * into v_after;
          elsif v_row.quantity = 0 then
            v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id, 'name', v_row.name,
              'reason', v_row.name || ' is at 0. Set the remaining amount instead.');
            continue;
          else
            update public.pantry_items set stock_status = v_status where id = v_item_id returning * into v_after;
          end if;
        else
          update public.pantry_items set stock_status = v_status, quantity_label = v_status,
            quantity_needs_review = false
          where id = v_item_id returning * into v_after;
        end if;
        v_deltas := v_deltas || jsonb_build_object(
          'pantry_item_id', v_item_id, 'name', v_row.name, 'op', 'status',
          'before', public.pantry_snapshot(v_row), 'after', public.pantry_snapshot(v_after));
      else
        v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id, 'reason', 'Unknown change ' || v_op || '.');
        continue;
      end if;
      v_items := v_items || to_jsonb(v_after);
    end loop;

    if jsonb_array_length(v_conflicts) > 0 then
      raise exception 'inventory_conflict' using errcode = 'PX001';
    end if;

    update public.inventory_events set payload = jsonb_build_object('deltas', v_deltas) where id = v_event;
  exception
    when unique_violation then
      select * into v_existing from public.inventory_events where idempotency_key = p_key;
      if v_existing.user_id is distinct from p_user_id then
        raise exception 'That pantry update cannot be replayed.' using errcode = '42501';
      end if;
      return jsonb_build_object('status', 'already_applied', 'event_id', v_existing.id, 'conflicts', '[]'::jsonb, 'items', '[]'::jsonb);
    when sqlstate 'PX001' then
      -- Everything in this block, including the event row, is rolled back.
      return jsonb_build_object('status', 'conflict', 'event_id', null, 'conflicts', v_conflicts, 'items', '[]'::jsonb);
  end;

  return jsonb_build_object('status', 'applied', 'event_id', v_event, 'conflicts', '[]'::jsonb, 'items', v_items);
end;
$$;

-- ---------------------------------------------------------------------------
-- inventory_undo: a compensating event. It adds back what was used onto the
-- current balance, so later purchases and edits are kept. Applies once.
-- ---------------------------------------------------------------------------

create or replace function public.inventory_undo(p_user_id uuid, p_event_id uuid)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_source public.inventory_events;
  v_existing public.inventory_events;
  v_ids uuid[];
  v_delta jsonb;
  v_row public.pantry_items;
  v_after public.pantry_items;
  v_event uuid;
  v_cur numeric;
  v_new numeric;
  v_conflicts jsonb := '[]'::jsonb;
  v_items jsonb := '[]'::jsonb;
  v_item_id uuid;
begin
  select * into v_source from public.inventory_events where id = p_event_id;
  if not found or v_source.user_id is distinct from p_user_id
     or v_source.event_type in ('cook_undo', 'purchase') or v_source.status <> 'applied' then
    return jsonb_build_object('status', 'not_found', 'event_id', null, 'conflicts', '[]'::jsonb, 'items', '[]'::jsonb);
  end if;

  select array_agg(distinct (d->>'pantry_item_id')::uuid order by (d->>'pantry_item_id')::uuid)
  into v_ids
  from jsonb_array_elements(coalesce(v_source.payload->'deltas', '[]'::jsonb)) d;
  perform 1 from public.pantry_items where id = any(coalesce(v_ids, '{}'::uuid[])) order by id for update;

  select * into v_existing from public.inventory_events
  where compensates_event_id = p_event_id and status = 'applied';
  if found then
    return jsonb_build_object('status', 'already_applied', 'event_id', v_existing.id, 'conflicts', '[]'::jsonb, 'items', '[]'::jsonb);
  end if;

  begin
    insert into public.inventory_events (user_id, idempotency_key, event_type, compensates_event_id, status, payload)
    values (p_user_id, 'undo:' || p_event_id::text, 'cook_undo', p_event_id, 'applied',
            jsonb_build_object('undo_of', p_event_id))
    returning id into v_event;

    for v_delta in select * from jsonb_array_elements(coalesce(v_source.payload->'deltas', '[]'::jsonb)) loop
      v_item_id := (v_delta->>'pantry_item_id')::uuid;
      select * into v_row from public.pantry_items where id = v_item_id;
      if not found or v_row.user_id is distinct from p_user_id then
        v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id,
          'reason', coalesce(v_delta->>'name', 'An item') || ' is no longer in the pantry, so nothing was undone.');
        continue;
      end if;

      if v_delta->>'op' in ('deduct', 'add') then
        if v_row.tracking_mode <> 'exact' or public.qty_family(v_row.unit) is distinct from v_delta->>'family' then
          v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id,
            'reason', v_row.name || ' is no longer tracked in the same kind of unit, so nothing was undone.');
          continue;
        end if;
        v_cur := v_row.quantity * public.qty_factor(v_row.unit);
        v_new := case when v_delta->>'op' = 'deduct' then v_cur + (v_delta->>'base')::numeric
                      else v_cur - (v_delta->>'base')::numeric end;
        if v_new < 0 then
          v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id,
            'reason', 'Some of the ' || v_row.name || ' has already been used, so nothing was undone.');
          continue;
        end if;
        v_after := public.pantry_write_exact(v_item_id, v_new, v_delta->>'family',
          case when v_delta->>'op' = 'deduct' then 'enough' else v_row.stock_status end);
      else
        -- Absolute changes are restored only if nothing else touched the row since.
        if public.pantry_snapshot(v_row) - 'quantity_label' <> (v_delta->'after') - 'quantity_label'
           and not (v_row.quantity = nullif(v_delta->'after'->>'quantity', '')::numeric
                    and v_row.unit is not distinct from v_delta->'after'->>'unit'
                    and v_row.stock_status = v_delta->'after'->>'stock_status'
                    and v_row.tracking_mode = v_delta->'after'->>'tracking_mode') then
          v_conflicts := v_conflicts || jsonb_build_object('pantry_item_id', v_item_id,
            'reason', v_row.name || ' changed after cooking, so nothing was undone.');
          continue;
        end if;
        update public.pantry_items
        set tracking_mode = v_delta->'before'->>'tracking_mode',
            quantity = nullif(v_delta->'before'->>'quantity', '')::numeric,
            unit = nullif(v_delta->'before'->>'unit', ''),
            stock_status = v_delta->'before'->>'stock_status',
            quantity_label = v_delta->'before'->>'quantity_label'
        where id = v_item_id
        returning * into v_after;
      end if;
      v_items := v_items || to_jsonb(v_after);
    end loop;

    if jsonb_array_length(v_conflicts) > 0 then
      raise exception 'inventory_conflict' using errcode = 'PX001';
    end if;
  exception
    when unique_violation then
      select * into v_existing from public.inventory_events
      where compensates_event_id = p_event_id and status = 'applied';
      return jsonb_build_object('status', 'already_applied', 'event_id', v_existing.id, 'conflicts', '[]'::jsonb, 'items', '[]'::jsonb);
    when sqlstate 'PX001' then
      return jsonb_build_object('status', 'conflict', 'event_id', null, 'conflicts', v_conflicts, 'items', '[]'::jsonb);
  end;

  return jsonb_build_object('status', 'applied', 'event_id', v_event, 'conflicts', '[]'::jsonb, 'items', v_items);
end;
$$;

-- ---------------------------------------------------------------------------
-- shopping_transfer: purchased items move to the pantry in one transaction.
-- A purchase adds to a compatible exact batch; it never overwrites a number.
-- Different brands, expiry dates, storage or unit families stay separate batches.
--
-- p_lines: [{ shopping_item_id, name, tracking_mode, quantity?, unit?, stock_status?,
--             brand_variant?, storage, expiry_date?, use_soon?, target_pantry_item_id? }]
-- target_pantry_item_id is chosen by the API using canonical ingredient identity.
-- ---------------------------------------------------------------------------

create or replace function public.shopping_transfer(p_user_id uuid, p_key text, p_lines jsonb)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_existing public.inventory_events;
  v_shop_ids uuid[];
  v_pantry_ids uuid[];
  v_event uuid;
  v_line jsonb;
  v_shop public.shopping_list;
  v_target public.pantry_items;
  v_after public.pantry_items;
  v_target_id uuid;
  v_mode text;
  v_unit text;
  v_family text;
  v_amount numeric;
  v_status text;
  v_storage text;
  v_brand text;
  v_expiry date;
  v_name text;
  v_conflicts jsonb := '[]'::jsonb;
  v_deltas jsonb := '[]'::jsonb;
  v_items jsonb := '[]'::jsonb;
  v_moved uuid[] := '{}'::uuid[];
  v_skipped uuid[] := '{}'::uuid[];
  v_inserted int := 0;
  v_added int := 0;
begin
  if coalesce(trim(p_key), '') = '' then
    raise exception 'A transfer needs an idempotency key.' using errcode = '22023';
  end if;

  select array_agg(distinct (l->>'shopping_item_id')::uuid order by (l->>'shopping_item_id')::uuid)
  into v_shop_ids from jsonb_array_elements(coalesce(p_lines, '[]'::jsonb)) l
  where coalesce(l->>'shopping_item_id', '') <> '';
  select array_agg(distinct (l->>'target_pantry_item_id')::uuid order by (l->>'target_pantry_item_id')::uuid)
  into v_pantry_ids from jsonb_array_elements(coalesce(p_lines, '[]'::jsonb)) l
  where coalesce(l->>'target_pantry_item_id', '') <> '';
  perform 1 from public.shopping_list where id = any(coalesce(v_shop_ids, '{}'::uuid[])) order by id for update;
  perform 1 from public.pantry_items where id = any(coalesce(v_pantry_ids, '{}'::uuid[])) order by id for update;

  select * into v_existing from public.inventory_events where idempotency_key = p_key;
  if found then
    if v_existing.user_id is distinct from p_user_id then
      raise exception 'That transfer cannot be replayed.' using errcode = '42501';
    end if;
    return jsonb_build_object('status', 'already_applied', 'event_id', v_existing.id,
      'moved_item_ids', coalesce(v_existing.payload->'moved_item_ids', '[]'::jsonb),
      'inserted_count', coalesce((v_existing.payload->>'inserted_count')::int, 0),
      'updated_count', coalesce((v_existing.payload->>'updated_count')::int, 0),
      'conflicts', '[]'::jsonb, 'items', '[]'::jsonb);
  end if;

  begin
    insert into public.inventory_events (user_id, idempotency_key, event_type, status)
    values (p_user_id, p_key, 'purchase', 'applied')
    returning id into v_event;

    for v_line in select * from jsonb_array_elements(coalesce(p_lines, '[]'::jsonb)) loop
      select * into v_shop from public.shopping_list where id = (v_line->>'shopping_item_id')::uuid;
      if not found then
        -- Already moved by an earlier attempt.
        v_skipped := v_skipped || (v_line->>'shopping_item_id')::uuid;
        continue;
      end if;
      if v_shop.user_id is distinct from p_user_id then
        v_conflicts := v_conflicts || jsonb_build_object('shopping_item_id', v_shop.id, 'reason', 'That shopping item is not available.');
        continue;
      end if;

      v_name := nullif(btrim(regexp_replace(coalesce(v_line->>'name', v_shop.name), '\s+', ' ', 'g')), '');
      v_storage := coalesce(nullif(v_line->>'storage', ''), 'pantry');
      v_brand := nullif(btrim(coalesce(v_line->>'brand_variant', '')), '');
      v_expiry := nullif(v_line->>'expiry_date', '')::date;
      v_mode := coalesce(nullif(v_line->>'tracking_mode', ''), 'approximate');
      v_unit := nullif(v_line->>'unit', '');
      v_family := public.qty_family(v_unit);
      v_amount := nullif(v_line->>'quantity', '')::numeric;
      v_status := case when v_line->>'stock_status' in ('enough', 'low') then v_line->>'stock_status' else 'enough' end;

      if v_name is null then
        v_conflicts := v_conflicts || jsonb_build_object('shopping_item_id', v_shop.id, 'reason', 'Each purchase needs a name.');
        continue;
      end if;
      if v_storage not in ('fridge', 'freezer', 'pantry') then
        v_conflicts := v_conflicts || jsonb_build_object('shopping_item_id', v_shop.id, 'reason', 'Storage must be fridge, freezer or pantry.');
        continue;
      end if;
      if v_mode = 'exact' and (v_family is null or v_amount is null or v_amount < 0) then
        v_conflicts := v_conflicts || jsonb_build_object('shopping_item_id', v_shop.id, 'name', v_name,
          'reason', 'Confirm how much ' || v_name || ' you bought, in g, kg, ml, L or count.');
        continue;
      end if;

      v_target_id := nullif(v_line->>'target_pantry_item_id', '')::uuid;
      v_target := null;
      if v_target_id is not null then
        select * into v_target from public.pantry_items where id = v_target_id;
        if not found or v_target.user_id is distinct from p_user_id
           or lower(coalesce(v_target.brand_variant, '')) <> lower(coalesce(v_brand, ''))
           or v_target.expiry_date is distinct from v_expiry
           or v_target.storage <> v_storage then
          v_target := null;
        end if;
      end if;

      if v_target is not null and v_target.id is not null and v_mode = 'exact' and v_target.tracking_mode = 'exact'
         and public.qty_family(v_target.unit) = v_family then
        v_after := public.pantry_write_exact(
          v_target.id,
          v_target.quantity * public.qty_factor(v_target.unit) + v_amount * public.qty_factor(v_unit),
          v_family, 'enough');
        update public.pantry_items set use_soon = use_soon or coalesce((v_line->>'use_soon')::boolean, false)
        where id = v_target.id returning * into v_after;
        v_added := v_added + 1;
        v_deltas := v_deltas || jsonb_build_object('pantry_item_id', v_target.id, 'op', 'add', 'family', v_family,
          'base', v_amount * public.qty_factor(v_unit), 'shopping_item_id', v_shop.id,
          'before', public.pantry_snapshot(v_target), 'after', public.pantry_snapshot(v_after));
      elsif v_target is not null and v_target.id is not null and v_mode <> 'exact' and v_target.tracking_mode <> 'exact' then
        update public.pantry_items
        set stock_status = v_status, quantity_label = v_status, quantity_needs_review = false,
            use_soon = use_soon or coalesce((v_line->>'use_soon')::boolean, false)
        where id = v_target.id returning * into v_after;
        v_added := v_added + 1;
        v_deltas := v_deltas || jsonb_build_object('pantry_item_id', v_target.id, 'op', 'status', 'shopping_item_id', v_shop.id,
          'before', public.pantry_snapshot(v_target), 'after', public.pantry_snapshot(v_after));
      else
        insert into public.pantry_items (
          user_id, name, storage, brand_variant, expiry_date, is_staple, use_soon,
          tracking_mode, quantity, unit, stock_status, quantity_label, quantity_needs_review
        ) values (
          p_user_id, v_name, v_storage, v_brand, v_expiry, false, coalesce((v_line->>'use_soon')::boolean, false),
          case when v_mode = 'exact' then 'exact' else 'approximate' end,
          case when v_mode = 'exact' then public.qty_amount_for(v_amount * public.qty_factor(v_unit), v_family) end,
          case when v_mode = 'exact' then public.qty_unit_for(v_amount * public.qty_factor(v_unit), v_family) end,
          case when v_mode = 'exact' then case when v_amount = 0 then 'out' else 'enough' end else v_status end,
          case when v_mode = 'exact'
               then public.qty_amount_for(v_amount * public.qty_factor(v_unit), v_family)::text || ' '
                    || public.qty_unit_for(v_amount * public.qty_factor(v_unit), v_family)
               else v_status end,
          false
        ) returning * into v_after;
        v_inserted := v_inserted + 1;
        v_deltas := v_deltas || jsonb_build_object('pantry_item_id', v_after.id, 'op', 'insert', 'shopping_item_id', v_shop.id);
      end if;

      delete from public.shopping_list where id = v_shop.id;
      v_moved := v_moved || v_shop.id;
      v_items := v_items || to_jsonb(v_after);
    end loop;

    if jsonb_array_length(v_conflicts) > 0 then
      raise exception 'inventory_conflict' using errcode = 'PX001';
    end if;

    update public.inventory_events
    set payload = jsonb_build_object('deltas', v_deltas, 'moved_item_ids', to_jsonb(v_moved),
                                     'inserted_count', v_inserted, 'updated_count', v_added)
    where id = v_event;
  exception
    when unique_violation then
      select * into v_existing from public.inventory_events where idempotency_key = p_key;
      return jsonb_build_object('status', 'already_applied', 'event_id', v_existing.id,
        'moved_item_ids', coalesce(v_existing.payload->'moved_item_ids', '[]'::jsonb),
        'inserted_count', 0, 'updated_count', 0, 'conflicts', '[]'::jsonb, 'items', '[]'::jsonb);
    when sqlstate 'PX001' then
      return jsonb_build_object('status', 'conflict', 'event_id', null, 'moved_item_ids', '[]'::jsonb,
        'inserted_count', 0, 'updated_count', 0, 'conflicts', v_conflicts, 'items', '[]'::jsonb);
  end;

  return jsonb_build_object('status', 'applied', 'event_id', v_event, 'moved_item_ids', to_jsonb(v_moved),
    'skipped_item_ids', to_jsonb(v_skipped), 'inserted_count', v_inserted, 'updated_count', v_added,
    'conflicts', '[]'::jsonb, 'items', v_items);
end;
$$;

-- Only the API (service role) may call these. They trust p_user_id.
revoke all on function public.inventory_apply(uuid, text, text, jsonb) from public;
revoke all on function public.inventory_undo(uuid, uuid) from public;
revoke all on function public.shopping_transfer(uuid, text, jsonb) from public;
do $$
begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on function public.inventory_apply(uuid, text, text, jsonb) from anon, authenticated';
    execute 'revoke all on function public.inventory_undo(uuid, uuid) from anon, authenticated';
    execute 'revoke all on function public.shopping_transfer(uuid, text, jsonb) from anon, authenticated';
  end if;
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    execute 'grant execute on function public.inventory_apply(uuid, text, text, jsonb) to service_role';
    execute 'grant execute on function public.inventory_undo(uuid, uuid) to service_role';
    execute 'grant execute on function public.shopping_transfer(uuid, text, jsonb) to service_role';
  end if;
end;
$$;

alter table public.inventory_events enable row level security;
drop policy if exists "Users read own inventory events" on public.inventory_events;
create policy "Users read own inventory events"
  on public.inventory_events for select
  using (auth.uid() = user_id);

-- Ask PostgREST to pick up the new functions.
notify pgrst, 'reload schema';
