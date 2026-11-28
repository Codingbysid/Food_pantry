"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { listShopping, moveCheckedToPantry, updateShoppingItem } from "@/lib/api";
import type { ShoppingItem, StoragePlace } from "@/lib/pantry";
import { STORAGE_OPTIONS } from "@/lib/pantry";
import { Shell } from "./Shell";

export function ShoppingScreen() {
  const [items, setItems] = useState<ShoppingItem[] | null>(null);
  const [error, setError] = useState("");
  const [moving, setMoving] = useState(false);
  const [notice, setNotice] = useState("");
  const [storage, setStorage] = useState<StoragePlace>("fridge");
  const [movedTo, setMovedTo] = useState<StoragePlace | null>(null);

  async function refresh() {
    const rows = await listShopping();
    setItems(rows);
    setError("");
  }

  useEffect(() => {
    let cancelled = false;
    listShopping()
      .then((rows) => {
        if (!cancelled) setItems(rows);
      })
      .catch((err: Error) => {
        if (!cancelled) {
          setItems([]);
          setError(err.message);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function toggle(item: ShoppingItem) {
    const next = !item.checked;
    setItems((current) => current?.map((row) => (row.id === item.id ? { ...row, checked: next } : row)) ?? current);
    try {
      await updateShoppingItem(item.id, { checked: next });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update that item.");
      await refresh().catch(() => undefined);
    }
  }

  async function moveChecked() {
    const checked = (items ?? []).filter((item) => item.checked);
    if (!checked.length) return;
    setMoving(true);
    setNotice("");
    setMovedTo(null);
    try {
      const result = await moveCheckedToPantry(
        checked.map((item) => item.id),
        storage,
      );
      const place = storage === "pantry" ? "pantry cupboard" : storage;
      setNotice(`Moved ${result.moved_count} to the ${place}.`);
      setMovedTo(storage);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not move those items.");
    } finally {
      setMoving(false);
    }
  }

  const checkedCount = items?.filter((item) => item.checked).length ?? 0;

  return (
    <Shell>
      <header className="mb-5">
        <h1 className="font-serif text-4xl tracking-tight">Shopping</h1>
        <p className="mt-2 text-muted">Check items off as you buy them, then move them into the pantry.</p>
      </header>

      {error ? (
        <p role="alert" className="mb-4 rounded-2xl bg-card px-4 py-3 text-sm text-[#9a3412] ring-1 ring-black/5">
          {error}
        </p>
      ) : null}
      {notice ? (
        <p className="mb-4 text-sm font-semibold text-herb">
          {notice}{" "}
          {movedTo ? (
            <Link href={`/pantry?tab=${movedTo}`} className="underline">
              See them in the {movedTo}
            </Link>
          ) : null}
        </p>
      ) : null}

      {items === null ? <p className="text-muted">Loading the list…</p> : null}

      {items && items.length === 0 && !error ? (
        <div className="rounded-3xl border border-dashed border-[#d9d0c3] px-5 py-10 text-center">
          <p className="font-serif text-3xl">Nothing to buy</p>
          <p className="mt-2 text-muted">Add a list from the Pantry tab and choose “Plan to buy”.</p>
        </div>
      ) : null}

      {items && items.length > 0 ? (
        <ul className="space-y-2">
          {items.map((item) => (
            <li key={item.id}>
              <label className="flex min-h-14 items-center gap-3 rounded-2xl bg-card px-4 py-3 ring-1 ring-black/5">
                <input
                  type="checkbox"
                  checked={item.checked}
                  onChange={() => toggle(item)}
                  className="h-5 w-5 accent-[#0f6e56]"
                />
                <span className={item.checked ? "text-muted line-through" : "text-lg"}>
                  {item.name}
                  {item.quantity_label && item.quantity_label.toLowerCase() !== "enough" ? (
                    <span className="ml-2 text-sm text-muted">{item.quantity_label}</span>
                  ) : null}
                </span>
              </label>
            </li>
          ))}
        </ul>
      ) : null}

      <div className="mt-5 space-y-2">
        <p className="text-sm font-semibold text-muted">Put checked items in</p>
        <div className="grid grid-cols-3 gap-2">
          {STORAGE_OPTIONS.map((place) => (
            <button
              key={place}
              type="button"
              aria-pressed={storage === place}
              onClick={() => setStorage(place)}
              className={`h-11 rounded-2xl text-sm font-semibold capitalize ${
                storage === place ? "bg-herb text-white" : "bg-card ring-1 ring-black/10"
              }`}
            >
              {place}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={moveChecked}
          disabled={moving || checkedCount === 0}
          className="h-12 w-full rounded-2xl bg-herb text-base font-semibold text-white disabled:opacity-50"
        >
          {moving ? "Moving…" : `Move checked to ${storage}${checkedCount ? ` (${checkedCount})` : ""}`}
        </button>
      </div>
    </Shell>
  );
}
