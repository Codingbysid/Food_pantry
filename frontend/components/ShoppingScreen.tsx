"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { addShoppingItem, deleteShoppingItem, listShopping, transferShoppingToPantry, updateShoppingItem } from "@/lib/api";
import type { ShoppingItem, StoragePlace } from "@/lib/pantry";
import { STORAGE_OPTIONS } from "@/lib/pantry";
import { UNITS } from "@/lib/quantity";
import { Shell } from "./Shell";
import { SkeletonCard } from "./SkeletonCard";
import { useToast } from "./ToastProvider";

export function ShoppingScreen() {
  const [items, setItems] = useState<ShoppingItem[] | null>(null);
  const [error, setError] = useState("");
  const [moving, setMoving] = useState(false);
  const [notice, setNotice] = useState("");
  const [storage, setStorage] = useState<StoragePlace>("fridge");
  const [movedTo, setMovedTo] = useState<StoragePlace | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const { toast } = useToast();
  const [newItemName, setNewItemName] = useState("");
  const [adding, setAdding] = useState(false);
  const [transferLines, setTransferLines] = useState<
    {
      shopping_item_id: string;
      name: string;
      tracking_mode: "exact" | "approximate";
      quantity: string;
      unit: string;
      stock_status: string;
      brand_variant: string;
      storage: StoragePlace;
      expiry_date: string;
    }[]
  >([]);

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

  async function addItem(e: React.FormEvent) {
    e.preventDefault();
    const name = newItemName.trim();
    if (!name) return;
    setAdding(true);
    setError("");
    try {
      const created = await addShoppingItem(name);
      setItems((curr) => [...(curr ?? []), created]);
      setNewItemName("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add item.");
    } finally {
      setAdding(false);
    }
  }

  async function removeItem(itemId: string) {
    setItems((curr) => curr?.filter((item) => item.id !== itemId) ?? curr);
    try {
      await deleteShoppingItem(itemId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete item.");
      await refresh().catch(() => undefined);
    }
  }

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

  function openTransferConfirm() {
    const checked = (items ?? []).filter((item) => item.checked);
    if (!checked.length) return;
    setTransferLines(
      checked.map((item) => ({
        shopping_item_id: item.id,
        name: item.name,
        tracking_mode: item.tracking_mode || (item.purchase_quantity || item.quantity ? "exact" : "approximate"),
        quantity: item.purchase_quantity ? String(item.purchase_quantity) : (item.quantity ? String(item.quantity) : ""),
        unit: item.purchase_unit || item.unit || "g",
        stock_status: "enough",
        brand_variant: item.brand_variant || "",
        storage: (item.storage as StoragePlace) || storage,
        expiry_date: "",
      }))
    );
    setConfirmOpen(true);
  }

  async function executeTransfer() {
    setMoving(true);
    setNotice("");
    setMovedTo(null);
    setError("");
    try {
      const key = crypto.randomUUID();
      const lines = transferLines.map((l) => ({
        shopping_item_id: l.shopping_item_id,
        name: l.name,
        tracking_mode: l.tracking_mode,
        quantity: l.tracking_mode === "exact" && l.quantity ? l.quantity : null,
        unit: l.tracking_mode === "exact" ? l.unit : null,
        stock_status: l.stock_status,
        brand_variant: l.brand_variant || null,
        storage: l.storage,
        expiry_date: l.expiry_date || null,
      }));
      const result = await transferShoppingToPantry(key, lines);
      const place = storage === "pantry" ? "pantry cupboard" : storage;
      const message = `Moved ${result.moved_item_ids.length} item(s) to the ${place}.`;
      setNotice(message);
      toast(message, "success");
      setMovedTo(storage);
      setConfirmOpen(false);
      await refresh();
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not move those items.";
      setError(message);
      toast(message, "error");
    } finally {
      setMoving(false);
    }
  }

  const checkedCount = items?.filter((item) => item.checked).length ?? 0;

  return (
    <Shell>
      <header className="mb-4">
        <h1 className="font-serif text-4xl tracking-tight">Shopping</h1>
        <p className="mt-2 text-muted">Check items off as you buy them, then move them into the pantry.</p>
      </header>

      <form onSubmit={addItem} className="mb-4 flex gap-2">
        <input
          value={newItemName}
          onChange={(e) => setNewItemName(e.target.value)}
          id="shopping-add"
          placeholder="Add an item to buy (e.g. olive oil)"
          aria-label="Add shopping item"
          className="h-12 min-w-0 flex-1 rounded-2xl bg-card px-4 ring-1 ring-black/10 focus:ring-herb outline-none text-base"
        />
        <button
          type="submit"
          disabled={adding || !newItemName.trim()}
          className="h-12 rounded-2xl bg-herb px-5 text-sm font-semibold text-white disabled:opacity-50"
        >
          {adding ? "Adding…" : "Add"}
        </button>
      </form>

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

      {items === null ? <SkeletonCard count={3} /> : null}

      {items && items.length === 0 && !error ? (
        <div className="kitchen-card rounded-3xl px-5 py-10 text-center">
          <p className="text-base text-muted">Nothing is waiting to be bought.</p>
          <a href="#shopping-add" className="mt-4 inline-flex min-h-10 items-center rounded-2xl bg-stone-900 px-4 text-sm font-semibold text-white">
            Add your first shopping item
          </a>
        </div>
      ) : null}

      {items && items.length > 0 ? (
        <ul className="space-y-2">
          {items.map((item) => (
            <li key={item.id} className="flex items-center gap-2 rounded-2xl bg-card px-4 py-3 ring-1 ring-black/5">
              <label className="flex flex-1 min-w-0 items-center gap-3 cursor-pointer">
                <input
                  type="checkbox"
                  checked={item.checked}
                  onChange={() => toggle(item)}
                  className="h-5 w-5 shrink-0 accent-[#0f6e56]"
                />
                <div className="flex-1 min-w-0">
                  <span className={item.checked ? "text-muted line-through text-lg" : "text-lg font-medium"}>
                    {item.name}
                  </span>
                  {(item.purchase_quantity || item.required_quantity || item.quantity_label) ? (
                    <div className="text-xs text-muted flex gap-2">
                      {item.required_quantity ? (
                        <span>Needs: {item.required_quantity} {item.required_unit || ""}</span>
                      ) : null}
                      {item.purchase_quantity ? (
                        <span className="font-semibold text-ink">To buy: {item.purchase_quantity} {item.purchase_unit || ""}</span>
                      ) : (
                        item.quantity_label && item.quantity_label.toLowerCase() !== "enough" ? (
                          <span>{item.quantity_label}</span>
                        ) : null
                      )}
                    </div>
                  ) : null}
                </div>
              </label>
              <button
                type="button"
                onClick={() => removeItem(item.id)}
                aria-label={`Remove ${item.name}`}
                className="h-8 w-8 shrink-0 rounded-full flex items-center justify-center text-sm font-semibold text-[#9a3412] hover:bg-black/5 transition-colors"
                title="Remove from shopping list"
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      ) : null}

      <div className="mt-5 space-y-2">
        <p className="text-sm font-semibold text-muted">Default storage location</p>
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
          onClick={openTransferConfirm}
          disabled={moving || checkedCount === 0}
          className="h-12 w-full rounded-2xl bg-herb text-base font-semibold text-white disabled:opacity-50"
        >
          {moving ? "Moving…" : `Move checked to pantry${checkedCount ? ` (${checkedCount})` : ""}`}
        </button>
      </div>

      {confirmOpen ? (
        <div className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 p-0 sm:items-center sm:p-6">
          <div
            role="dialog"
            aria-labelledby="confirm-transfer-title"
            className="max-h-[92dvh] w-full max-w-lg overflow-y-auto rounded-t-3xl bg-paper px-4 pb-[calc(1.5rem+env(safe-area-inset-bottom))] pt-4 sm:rounded-3xl"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 id="confirm-transfer-title" className="font-serif text-3xl">
                  Confirm purchases
                </h2>
                <p className="mt-1 text-sm text-muted">
                  Check exact amounts and storage before adding to your pantry.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setConfirmOpen(false)}
                className="text-sm font-semibold text-muted hover:text-ink"
              >
                Cancel
              </button>
            </div>

            <ul className="mt-4 space-y-3">
              {transferLines.map((line, idx) => (
                <li key={line.shopping_item_id} className="rounded-2xl bg-card p-3 ring-1 ring-black/5 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-base">{line.name}</span>
                    <select
                      value={line.storage}
                      onChange={(e) => {
                        const val = e.target.value as StoragePlace;
                        setTransferLines((prev) =>
                          prev.map((l, i) => (i === idx ? { ...l, storage: val } : l))
                        );
                      }}
                      className="h-8 rounded-xl bg-[#f6f1e8] px-2 text-xs font-semibold capitalize"
                    >
                      {STORAGE_OPTIONS.map((st) => (
                        <option key={st} value={st}>{st}</option>
                      ))}
                    </select>
                  </div>

                  <div className="flex gap-2">
                    <div className="flex-1">
                      <input
                        type="text"
                        inputMode="decimal"
                        placeholder="Amount"
                        value={line.quantity}
                        onChange={(e) => {
                          const val = e.target.value;
                          setTransferLines((prev) =>
                            prev.map((l, i) =>
                              i === idx
                                ? { ...l, quantity: val, tracking_mode: val ? "exact" : "approximate" }
                                : l
                            )
                          );
                        }}
                        className="h-10 w-full rounded-xl bg-[#f6f1e8] px-3 text-sm font-medium outline-none"
                      />
                    </div>
                    <select
                      value={line.unit}
                      onChange={(e) => {
                        const val = e.target.value;
                        setTransferLines((prev) =>
                          prev.map((l, i) => (i === idx ? { ...l, unit: val } : l))
                        );
                      }}
                      className="h-10 rounded-xl bg-[#f6f1e8] px-2 text-sm font-semibold"
                    >
                      {UNITS.map((u) => (
                        <option key={u} value={u}>{u}</option>
                      ))}
                    </select>
                  </div>

                  <div className="flex gap-2">
                    <input
                      type="text"
                      placeholder="Brand or variant (optional)"
                      value={line.brand_variant}
                      onChange={(e) => {
                        const val = e.target.value;
                        setTransferLines((prev) =>
                          prev.map((l, i) => (i === idx ? { ...l, brand_variant: val } : l))
                        );
                      }}
                      className="h-9 flex-1 rounded-xl bg-[#f6f1e8] px-3 text-xs"
                    />
                    <input
                      type="date"
                      value={line.expiry_date}
                      onChange={(e) => {
                        const val = e.target.value;
                        setTransferLines((prev) =>
                          prev.map((l, i) => (i === idx ? { ...l, expiry_date: val } : l))
                        );
                      }}
                      className="h-9 rounded-xl bg-[#f6f1e8] px-2 text-xs"
                    />
                  </div>
                </li>
              ))}
            </ul>

            <div className="mt-4 flex gap-2">
              <button
                type="button"
                onClick={() => setConfirmOpen(false)}
                className="h-12 flex-1 rounded-2xl bg-card font-semibold ring-1 ring-black/10"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={executeTransfer}
                disabled={moving}
                className="h-12 flex-[2] rounded-2xl bg-herb font-semibold text-white disabled:opacity-50"
              >
                {moving ? "Adding to pantry…" : "Confirm & add to pantry"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </Shell>
  );
}
