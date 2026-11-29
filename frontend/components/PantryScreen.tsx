"use client";

import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  addShoppingItem,
  confirmGroceries,
  deletePantryItem,
  listPantry,
  markPantryItemOut,
  parseGroceries,
  syncStaples,
  updatePantryItem,
} from "@/lib/api";
import type { GroceryDestination, PantryDraft, PantryItem, StoragePlace } from "@/lib/pantry";
import { STORAGE_OPTIONS } from "@/lib/pantry";
import { computeCombinedPantryTotals, formatStockDisplay, UNITS } from "@/lib/quantity";
import { STAPLES } from "@/lib/staples";
import { Shell } from "./Shell";
import { SkeletonCard } from "./SkeletonCard";
import { StockSheet } from "./StockSheet";
import { useToast } from "./ToastProvider";

type Tab = "all" | "use_soon" | StoragePlace;
type DraftRow = PantryDraft & { clientId: string };

function newDraft(partial: Partial<PantryDraft> = {}): DraftRow {
  return {
    clientId: crypto.randomUUID(),
    name: "",
    quantity_label: "enough",
    storage: "pantry",
    brand_variant: null,
    is_staple: false,
    use_soon: false,
    expiry_date: null,
    ...partial,
  };
}

const TABS: { id: Tab; label: string }[] = [
  { id: "all", label: "All" },
  { id: "use_soon", label: "Use soon" },
  { id: "fridge", label: "Fridge" },
  { id: "freezer", label: "Freezer" },
  { id: "pantry", label: "Pantry" },
];

function blankDraft(): DraftRow {
  return newDraft();
}

function fromParsed(item: {
  name: string;
  quantity_label: string | null;
  quantity?: string | number | null;
  unit?: string | null;
  storage: StoragePlace;
  brand_variant: string | null;
  use_soon: boolean;
}): DraftRow {
  return {
    clientId: crypto.randomUUID(),
    name: item.name,
    quantity_label: item.quantity_label || "enough",
    quantity: item.quantity,
    unit: item.unit,
    storage: item.storage,
    brand_variant: item.brand_variant,
    is_staple: false,
    use_soon: item.use_soon,
    expiry_date: null,
  };
}

function tabFromLocation(): Tab | null {
  if (typeof window === "undefined") return null;
  const value = new URLSearchParams(window.location.search).get("tab");
  if (value === "all" || value === "use_soon" || value === "fridge" || value === "freezer" || value === "pantry") {
    return value;
  }
  return null;
}

export function PantryScreen() {
  const [tab, setTab] = useState<Tab>("all");
  const [items, setItems] = useState<PantryItem[] | null>(null);
  const [staplesOnHand, setStaplesOnHand] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [text, setText] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [parsing, setParsing] = useState(false);
  const [drafts, setDrafts] = useState<DraftRow[] | null>(null);
  const [manualName, setManualName] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<PantryDraft | null>(null);
  const loadId = useRef(0);
  const [destination, setDestination] = useState<GroceryDestination>("pantry");
  const [confirming, setConfirming] = useState(false);
  const [staplesOpen, setStaplesOpen] = useState(false);
  const [savingStaples, setSavingStaples] = useState(false);
  const [stockSheetItem, setStockSheetItem] = useState<{ item: PantryItem; mode: "add" | "set" } | null>(null);
  const [addingManual, setAddingManual] = useState(false);
  const [addingToShoppingId, setAddingToShoppingId] = useState<string | null>(null);
  const manualSubmitRef = useRef(false);
  const toShoppingRef = useRef<string | null>(null);
  const { toast } = useToast();
  const combinedTotals = useMemo(() => computeCombinedPantryTotals(items ?? []), [items]);

  async function load(nextTab = tab) {
    const rows = await listPantry(
      nextTab === "use_soon" ? { useSoon: true } : nextTab === "all" ? undefined : { storage: nextTab },
    );
    setItems(rows);
    if (nextTab === "all") {
      const owned = new Set(rows.filter((row) => row.is_staple).map((row) => row.name.toLowerCase()));
      setStaplesOnHand(STAPLES.filter((name) => owned.has(name.toLowerCase())));
    }
    setError("");
  }

  useEffect(() => {
    const requested = tabFromLocation();
    if (!requested) return;
    const timer = window.setTimeout(() => setTab(requested), 0);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    const requestId = ++loadId.current;
    const filter = tab === "use_soon" ? { useSoon: true as const } : tab === "all" ? undefined : { storage: tab };
    listPantry(filter)
      .then((rows) => {
        if (requestId !== loadId.current) return;
        setItems(rows);
        if (tab === "all") {
          const owned = new Set(rows.filter((row) => row.is_staple).map((row) => row.name.toLowerCase()));
          setStaplesOnHand(STAPLES.filter((name) => owned.has(name.toLowerCase())));
        }
        setError("");
      })
      .catch((err: Error) => {
        if (requestId !== loadId.current) return;
        setItems([]);
        setError(err.message);
      });
  }, [tab]);

  async function onParse(event: FormEvent) {
    event.preventDefault();
    if (!text.trim() && !photo) {
      setError("Paste a list or add a photo.");
      return;
    }
    setParsing(true);
    setError("");
    try {
      const parsed = await parseGroceries(text, photo);
      setDrafts(parsed.items.map(fromParsed));
      setDestination("pantry");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not read that.");
    } finally {
      setParsing(false);
    }
  }

  async function onConfirm() {
    const ready = (drafts ?? []).filter((item) => item.name.trim());
    if (ready.length === 0) {
      setError("Keep at least one named item.");
      return;
    }
    setConfirming(true);
    setError("");
    try {
      await confirmGroceries(
        destination,
        ready.map((item) => ({
          name: item.name,
          quantity_label: item.quantity_label,
          quantity: item.quantity,
          unit: item.unit,
          storage: item.storage,
          brand_variant: item.brand_variant,
          is_staple: item.is_staple,
          use_soon: item.use_soon,
          expiry_date: item.expiry_date,
        })),
      );
      setDrafts(null);
      setDestination("pantry");
      setText("");
      setPhoto(null);
      await load("all");
      setTab("all");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save those items.");
    } finally {
      setConfirming(false);
    }
  }

  async function addManual(event: FormEvent) {
    event.preventDefault();
    if (manualSubmitRef.current) return;
    const name = manualName.trim();
    if (!name) {
      setError("Type an item name, such as eggs.");
      return;
    }
    manualSubmitRef.current = true;
    setAddingManual(true);
    setError("");
    const targetStorage: StoragePlace =
      tab === "fridge" || tab === "freezer" || tab === "pantry"
        ? tab
        : /milk|yogurt|cream|cheese|butter|paneer|curd|tofu|chicken|meat|fish|salmon|shrimp|egg|spinach|berry|berries|cilantro/i.test(name)
        ? "fridge"
        : /frozen|ice cream/i.test(name)
        ? "freezer"
        : "pantry";
    try {
      await confirmGroceries("pantry", [
        {
          name,
          quantity_label: "enough",
          storage: targetStorage,
          brand_variant: null,
          is_staple: false,
          use_soon: targetStorage === "fridge" && /spinach|berries|salmon|fish|cilantro|chicken/i.test(name),
          expiry_date: null,
        },
      ]);
      setManualName("");
      toast(`Added to ${targetStorage}.`, "success");
      await load(tab);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not add that item.";
      setError(msg);
      toast(msg, "error");
    } finally {
      manualSubmitRef.current = false;
      setAddingManual(false);
    }
  }

  function startEdit(item: PantryItem) {
    setEditingId(item.id);
    setEditDraft({
      name: item.name,
      quantity_label: item.quantity_label,
      tracking_mode: item.tracking_mode,
      quantity: item.quantity,
      unit: item.unit,
      storage: item.storage,
      brand_variant: item.brand_variant,
      is_staple: item.is_staple,
      use_soon: item.use_soon,
      expiry_date: item.expiry_date,
    });
  }

  async function saveEdit(item: PantryItem) {
    if (!editDraft || !editDraft.name.trim()) {
      setError("An item needs a name.");
      return;
    }
    await patchItem(item, { ...editDraft, name: editDraft.name.trim() });
    setEditingId(null);
    setEditDraft(null);
  }

  async function patchItem(item: PantryItem, changes: Partial<PantryDraft>) {
    setItems((current) => current?.map((row) => (row.id === item.id ? { ...row, ...changes } : row)) ?? current);
    try {
      await updatePantryItem(item.id, changes);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update that item.");
      await load().catch(() => undefined);
    }
  }

  async function removeItem(item: PantryItem) {
    setItems((current) => current?.filter((row) => row.id !== item.id) ?? current);
    try {
      await deletePantryItem(item.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove that item.");
      await load().catch(() => undefined);
    }
  }

  async function toggleStaple(name: string) {
    const next = staplesOnHand.some((item) => item.toLowerCase() === name.toLowerCase())
      ? staplesOnHand.filter((item) => item.toLowerCase() !== name.toLowerCase())
      : [...staplesOnHand, name];
    setStaplesOnHand(next);
    setSavingStaples(true);
    try {
      await syncStaples(next);
      if (tab === "all") await load("all");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save staples.");
      await load("all").catch(() => undefined);
    } finally {
      setSavingStaples(false);
    }
  }

  return (
    <Shell>
      <header className="mb-5 flex items-end justify-between gap-3">
        <div>
          <h1 className="font-serif text-4xl tracking-tight">Pantry</h1>
          <p className="mt-2 text-muted">What you have, kept light enough to update while cooking.</p>
        </div>
        <button
          type="button"
          onClick={() => setStaplesOpen(true)}
          className="h-11 shrink-0 rounded-2xl bg-card px-3 text-sm font-semibold ring-1 ring-black/10"
        >
          Staples
        </button>
      </header>

      <form onSubmit={onParse} className="rounded-3xl bg-card p-3 ring-1 ring-black/5">
        <label htmlFor="quick-add" className="px-1 text-sm font-semibold text-muted">
          Quick add
        </label>
        <textarea
          id="quick-add"
          value={text}
          onChange={(event) => setText(event.target.value)}
          rows={2}
          placeholder="Paste a list or type items"
          className="mt-2 w-full rounded-2xl bg-[#f6f1e8] px-3 py-2.5 text-base outline-none ring-1 ring-transparent focus:ring-herb"
        />
        <div className="mt-2 flex gap-2">
          <label className="flex h-12 flex-1 cursor-pointer items-center justify-center rounded-2xl bg-[#f6f1e8] px-3 text-sm font-semibold">
            {photo ? photo.name : "Photo"}
            <input
              type="file"
              accept="image/*"
              capture="environment"
              className="sr-only"
              onChange={(event) => setPhoto(event.target.files?.[0] ?? null)}
            />
          </label>
          <button
            type="submit"
            disabled={parsing}
            className="h-12 flex-1 rounded-2xl bg-herb font-semibold text-white disabled:opacity-60"
          >
            {parsing ? "Reading…" : "Review"}
          </button>
        </div>
      </form>

      <form onSubmit={addManual} className="mt-3 flex gap-2">
        <input
          value={manualName}
          onChange={(event) => setManualName(event.target.value)}
          placeholder="Add one item, such as eggs"
          id="pantry-item-name"
          aria-label="Add a pantry item without a photo"
          className="h-12 min-w-0 flex-1 rounded-2xl bg-white px-3 ring-1 ring-stone-200"
        />
        <button
          type="submit"
          disabled={addingManual}
          className="h-12 rounded-2xl bg-card px-4 text-sm font-semibold ring-1 ring-black/10 disabled:opacity-50"
        >
          {addingManual ? "Adding…" : "Add"}
        </button>
      </form>

      {error ? (
        <p role="alert" className="mt-3 text-sm text-[#9a3412]">
          {error}
        </p>
      ) : null}

      {notice ? (
        <div className="mt-3 rounded-2xl bg-[#e6f4ea] px-4 py-2.5 text-sm font-semibold text-[#137333]">
          {notice}
        </div>
      ) : null}

      <div className="-mx-4 mt-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none]">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            aria-pressed={tab === item.id}
            onClick={() => {
              if (item.id === tab) return;
              setItems(null);
              setTab(item.id);
            }}
            className={`h-10 shrink-0 rounded-full px-4 text-sm font-semibold ${
              tab === item.id ? "bg-herb text-white" : "bg-card text-ink ring-1 ring-black/10"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {items === null && !error ? <SkeletonCard count={4} /> : null}
      {items && items.length === 0 ? (
        tab === "all" ? (
          <div className="kitchen-card mt-6 rounded-3xl px-5 py-10 text-center">
            <p className="text-base text-muted">Start with what is already in the kitchen.</p>
            <a href="#pantry-item-name" className="mt-4 inline-flex min-h-10 items-center rounded-2xl bg-stone-900 px-4 text-sm font-semibold text-white">
              Add your first pantry items
            </a>
          </div>
        ) : (
          <p className="mt-6 text-muted">Nothing in this view yet.</p>
        )
      ) : null}

      <ul className="mt-4 space-y-2">
        {items?.map((item) => {
          const amount = (item.quantity_label || "enough").toLowerCase();
          return (
            <li key={item.id} className="rounded-3xl bg-card px-4 py-3 ring-1 ring-black/5">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-lg font-semibold leading-tight">{item.name}</p>
                  <p className="text-sm capitalize text-muted">
                    {item.storage}
                    {item.brand_variant ? ` · ${item.brand_variant}` : ""}
                    {item.is_staple ? " · staple" : ""}
                  </p>
                </div>
                <div className="flex gap-2">
                  <button type="button" onClick={() => startEdit(item)} className="text-sm font-semibold">
                    Edit
                  </button>
                  <button type="button" onClick={() => removeItem(item)} className="text-sm font-semibold text-[#9a3412]">
                    Remove
                  </button>
                </div>
              </div>
              {editingId === item.id && editDraft ? (
                <div className="mt-3 grid gap-2">
                  <input aria-label="Item name" value={editDraft.name} onChange={(event) => setEditDraft({ ...editDraft, name: event.target.value })} className="h-11 rounded-xl bg-[#f6f1e8] px-3" />
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      aria-label="Quantity amount"
                      inputMode="decimal"
                      placeholder="Amount (e.g. 500)"
                      value={editDraft.quantity !== undefined && editDraft.quantity !== null ? String(editDraft.quantity) : ""}
                      onChange={(event) => setEditDraft({ ...editDraft, quantity: event.target.value || null, tracking_mode: event.target.value ? "exact" : "approximate" })}
                      className="h-11 rounded-xl bg-[#f6f1e8] px-3"
                    />
                    <select
                      aria-label="Unit"
                      value={editDraft.unit || "g"}
                      onChange={(event) => setEditDraft({ ...editDraft, unit: event.target.value })}
                      className="h-11 rounded-xl bg-[#f6f1e8] px-3 font-semibold"
                    >
                      {UNITS.map((u) => (
                        <option key={u} value={u}>{u}</option>
                      ))}
                    </select>
                  </div>
                  <input aria-label="Brand or variant" value={editDraft.brand_variant || ""} onChange={(event) => setEditDraft({ ...editDraft, brand_variant: event.target.value || null })} className="h-11 rounded-xl bg-[#f6f1e8] px-3" placeholder="Brand or variant" />
                  <select aria-label="Storage" value={editDraft.storage} onChange={(event) => setEditDraft({ ...editDraft, storage: event.target.value as StoragePlace })} className="h-11 rounded-xl bg-[#f6f1e8] px-3">
                    {STORAGE_OPTIONS.map((place) => (
                      <option key={place} value={place}>{place}</option>
                    ))}
                  </select>
                  <input aria-label="Expiry date" type="date" value={editDraft.expiry_date || ""} onChange={(event) => setEditDraft({ ...editDraft, expiry_date: event.target.value || null })} className="h-11 rounded-xl bg-[#f6f1e8] px-3" />
                  <button type="button" onClick={() => saveEdit(item)} className="h-11 rounded-2xl bg-herb font-semibold text-white">
                    Save item
                  </button>
                </div>
              ) : null}
              <div className="mt-3 flex flex-wrap gap-2 items-center">
                <span className="inline-flex h-9 items-center rounded-full bg-[#efeae2] px-3 text-sm font-semibold">
                  {formatStockDisplay(item)}
                </span>
                {combinedTotals[item.id] ? (
                  <span className="inline-flex h-9 items-center rounded-full bg-[#e7f3ef] px-3 text-xs font-semibold text-herb">
                    Total: {combinedTotals[item.id].display}
                  </span>
                ) : null}
                {item.tracking_mode === "exact" ? (
                  <>
                    <button
                      type="button"
                      onClick={() => setStockSheetItem({ item, mode: "add" })}
                      className="h-9 rounded-full bg-[#f6f1e8] px-3 text-xs font-semibold text-herb hover:bg-black/5"
                    >
                      + Add stock
                    </button>
                    <button
                      type="button"
                      onClick={() => setStockSheetItem({ item, mode: "set" })}
                      className="h-9 rounded-full bg-[#f6f1e8] px-3 text-xs font-semibold text-ink hover:bg-black/5"
                    >
                      Set remaining
                    </button>
                  </>
                ) : null}
                <button
                  type="button"
                  aria-pressed={(item.stock_status || amount) === "enough"}
                  onClick={() => patchItem(item, { stock_status: "enough", quantity_label: "enough" })}
                  className={`h-9 rounded-full px-3 text-xs font-semibold ${
                    (item.stock_status || amount) === "enough" ? "bg-herb text-white" : "bg-[#efeae2]"
                  }`}
                >
                  Enough
                </button>
                <button
                  type="button"
                  aria-pressed={(item.stock_status || amount) === "low"}
                  onClick={() => patchItem(item, { stock_status: "low", quantity_label: "low" })}
                  className={`h-9 rounded-full px-3 text-xs font-semibold ${
                    (item.stock_status || amount) === "low" ? "bg-[#9a3412] text-white" : "bg-[#efeae2]"
                  }`}
                >
                  Low
                </button>
                <button
                  type="button"
                  aria-pressed={(item.stock_status || amount) === "out"}
                  onClick={async () => {
                    try {
                      const updated = await markPantryItemOut(item.id);
                      setItems((curr) => curr?.map((r) => (r.id === item.id ? updated : r)) ?? curr);
                    } catch (err) {
                      setError(err instanceof Error ? err.message : "Failed to mark out.");
                    }
                  }}
                  className={`h-9 rounded-full px-3 text-xs font-semibold ${
                    (item.stock_status || amount) === "out" ? "bg-black/80 text-white" : "bg-[#efeae2]"
                  }`}
                >
                  Mark out
                </button>
                <button
                  type="button"
                  aria-pressed={item.use_soon}
                  onClick={() => patchItem(item, { use_soon: !item.use_soon })}
                  className={`h-9 rounded-full px-3 text-xs font-semibold ${
                    item.use_soon ? "bg-banner text-banner-ink" : "bg-[#efeae2]"
                  }`}
                >
                  Use soon
                </button>
                <button
                  type="button"
                  disabled={addingToShoppingId === item.id}
                  onClick={async () => {
                    if (toShoppingRef.current === item.id) return;
                    toShoppingRef.current = item.id;
                    setAddingToShoppingId(item.id);
                    try {
                      const numericQty =
                        item.tracking_mode === "exact" && item.quantity !== null && item.quantity !== undefined && Number(item.quantity) > 0
                          ? item.quantity
                          : null;
                      const unitForShop = numericQty !== null ? item.unit : null;
                      await addShoppingItem(
                        item.name,
                        numericQty,
                        unitForShop,
                        item.storage,
                        item.brand_variant,
                      );
                      setError("");
                      const msg = `Added ${item.name} to shopping list.`;
                      setNotice(msg);
                      toast(msg, "success");
                      setTimeout(() => setNotice(""), 3500);
                    } catch (err) {
                      const msg = err instanceof Error ? err.message : "Failed to add to shopping.";
                      setError(msg);
                      toast(msg, "error");
                    } finally {
                      toShoppingRef.current = null;
                      setAddingToShoppingId(null);
                    }
                  }}
                  className="h-9 rounded-full bg-[#f6f1e8] px-3 text-xs font-semibold text-muted hover:text-ink disabled:opacity-50"
                >
                  {addingToShoppingId === item.id ? "Adding…" : "+ To shopping"}
                </button>
              </div>
            </li>
          );
        })}
      </ul>

      {drafts ? (
        <div className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 p-0 sm:items-center sm:p-6">
          <div
            role="dialog"
            aria-labelledby="confirm-title"
            className="max-h-[92dvh] w-full max-w-lg overflow-y-auto rounded-t-3xl bg-paper px-4 pb-0 pt-4 sm:rounded-3xl"
          >
            <h2 id="confirm-title" className="font-serif text-3xl">
              Check these items
            </h2>
            <div className="mt-3 grid grid-cols-2 gap-2" role="radiogroup" aria-label="Where to save">
              <button
                type="button"
                role="radio"
                aria-checked={destination === "pantry"}
                onClick={() => setDestination("pantry")}
                className={`min-h-12 rounded-2xl px-2 text-sm font-semibold ${
                  destination === "pantry" ? "bg-herb text-white" : "bg-card ring-1 ring-black/10"
                }`}
              >
                Add to Pantry (I have these)
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={destination === "shopping_list"}
                onClick={() => setDestination("shopping_list")}
                className={`min-h-12 rounded-2xl px-2 text-sm font-semibold ${
                  destination === "shopping_list" ? "bg-herb text-white" : "bg-card ring-1 ring-black/10"
                }`}
              >
                Add to Shopping List (Plan to buy)
              </button>
            </div>
            <ul className="mt-4 space-y-3">
              {drafts.map((item, index) => (
                <li key={item.clientId} className="rounded-3xl bg-card p-3 ring-1 ring-black/5">
                  <div className="flex gap-2">
                    <input
                      aria-label={`Item ${index + 1} name`}
                      value={item.name}
                      onChange={(event) =>
                        setDrafts((current) =>
                          current?.map((row, rowIndex) =>
                            rowIndex === index ? { ...row, name: event.target.value } : row,
                          ) ?? current,
                        )
                      }
                      className="h-11 min-w-0 flex-1 rounded-xl bg-[#f6f1e8] px-3 text-base"
                    />
                    <button
                      type="button"
                      onClick={() => setDrafts((current) => current?.filter((_, rowIndex) => rowIndex !== index) ?? current)}
                      className="text-sm font-semibold text-[#9a3412]"
                    >
                      Delete
                    </button>
                  </div>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {["enough", "low"].map((label) => (
                      <button
                        key={label}
                        type="button"
                        aria-pressed={(item.quantity_label || "enough").toLowerCase() === label}
                        onClick={() =>
                          setDrafts((current) =>
                            current?.map((row, rowIndex) =>
                              rowIndex === index ? { ...row, quantity_label: label } : row,
                            ) ?? current,
                          )
                        }
                        className={`h-9 rounded-full px-3 text-sm font-semibold capitalize ${
                          (item.quantity_label || "enough").toLowerCase() === label ? "bg-herb text-white" : "bg-[#efeae2]"
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                    <input
                      aria-label={`Custom amount for ${item.name || "item"}`}
                      value={
                        ["enough", "low"].includes((item.quantity_label || "").toLowerCase())
                          ? ""
                          : item.quantity_label || ""
                      }
                      placeholder="Custom amount"
                      onChange={(event) =>
                        setDrafts((current) =>
                          current?.map((row, rowIndex) =>
                            rowIndex === index ? { ...row, quantity_label: event.target.value || "enough" } : row,
                          ) ?? current,
                        )
                      }
                      className="h-9 min-w-28 flex-1 rounded-full bg-[#efeae2] px-3 text-sm"
                    />
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <select
                      aria-label={`Storage for ${item.name || "item"}`}
                      value={item.storage}
                      onChange={(event) =>
                        setDrafts((current) =>
                          current?.map((row, rowIndex) =>
                            rowIndex === index ? { ...row, storage: event.target.value as StoragePlace } : row,
                          ) ?? current,
                        )
                      }
                      className="h-10 rounded-xl bg-[#f6f1e8] px-2 text-sm capitalize"
                    >
                      {STORAGE_OPTIONS.map((place) => (
                        <option key={place} value={place}>
                          {place}
                        </option>
                      ))}
                    </select>
                    <label className="flex h-10 items-center gap-2 text-sm font-semibold">
                      <input
                        type="checkbox"
                        checked={item.use_soon}
                        onChange={(event) =>
                          setDrafts((current) =>
                            current?.map((row, rowIndex) =>
                              rowIndex === index ? { ...row, use_soon: event.target.checked } : row,
                            ) ?? current,
                          )
                        }
                        className="h-4 w-4 accent-[#0f6e56]"
                      />
                      Use soon
                    </label>
                    <input
                      aria-label={`Variant for ${item.name || "item"}`}
                      value={item.brand_variant ?? ""}
                      placeholder="Variant, if it matters"
                      onChange={(event) =>
                        setDrafts((current) =>
                          current?.map((row, rowIndex) =>
                            rowIndex === index ? { ...row, brand_variant: event.target.value || null } : row,
                          ) ?? current,
                        )
                      }
                      className="h-10 min-w-36 flex-1 rounded-xl bg-[#f6f1e8] px-3 text-sm"
                    />
                  </div>
                </li>
              ))}
            </ul>
            <button
              type="button"
              onClick={() => setDrafts((current) => [...(current ?? []), blankDraft()])}
              className="mt-3 h-11 w-full rounded-2xl border border-dashed border-[#d9d0c3] text-sm font-semibold"
            >
              Add another
            </button>
            <div className="sticky bottom-0 -mx-4 mt-4 flex gap-2 border-t border-black/5 bg-paper/95 px-4 pb-[calc(1rem+env(safe-area-inset-bottom))] pt-3 backdrop-blur-md">
              <button
                type="button"
                onClick={() => {
                  setDrafts(null);
                  setDestination("pantry");
                }}
                className="h-12 flex-1 rounded-2xl bg-card font-semibold ring-1 ring-black/10"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={onConfirm}
                disabled={confirming}
                className="h-12 flex-[2] rounded-2xl bg-herb font-semibold text-white disabled:opacity-60"
              >
                {confirming ? "Saving…" : destination === "pantry" ? "Save to pantry" : "Save to shopping list"}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {staplesOpen ? (
        <div className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 sm:items-center sm:p-6">
          <div
            role="dialog"
            aria-labelledby="staples-title"
            className="max-h-[88dvh] w-full max-w-lg overflow-y-auto rounded-t-3xl bg-paper px-4 pb-[calc(1.5rem+env(safe-area-inset-bottom))] pt-4 sm:rounded-3xl"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 id="staples-title" className="font-serif text-3xl">
                  Staples
                </h2>
                <p className="mt-1 text-sm text-muted">
                  {savingStaples ? "Saving…" : "Turn on what you keep around. It saves immediately."}
                </p>
              </div>
              <button type="button" onClick={() => setStaplesOpen(false)} className="h-10 px-2 font-semibold">
                Done
              </button>
            </div>
            <ul className="mt-4 space-y-2">
              {STAPLES.map((name) => {
                const on = staplesOnHand.some((item) => item.toLowerCase() === name.toLowerCase());
                return (
                  <li key={name}>
                    <button
                      type="button"
                      aria-pressed={on}
                      onClick={() => toggleStaple(name)}
                      className={`flex h-12 w-full items-center justify-between rounded-2xl px-4 text-left font-semibold ${
                        on ? "bg-herb text-white" : "bg-card ring-1 ring-black/10"
                      }`}
                    >
                      {name}
                      <span className="text-sm">{on ? "On" : "Off"}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        </div>
      ) : null}

      {stockSheetItem ? (
        <StockSheet
          item={stockSheetItem.item}
          mode={stockSheetItem.mode}
          onClose={() => setStockSheetItem(null)}
          onSuccess={(updated) => {
            setItems((curr) => curr?.map((r) => (r.id === updated.id ? updated : r)) ?? curr);
          }}
        />
      ) : null}
    </Shell>
  );
}
