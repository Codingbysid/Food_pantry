"use client";

import { useEffect, useState } from "react";
import { listPantry, postCookUpdate } from "@/lib/api";
import type { PantryItem } from "@/lib/pantry";

type Status = "enough" | "low" | "out";

type Props = {
  ingredientNames: string[];
  open: boolean;
  onClose: () => void;
};

function matches(pantryName: string, ingredientName: string) {
  const left = pantryName.trim().toLowerCase();
  const right = ingredientName.trim().toLowerCase();
  if (left.length < 3 || right.length < 3) return left === right;
  return left === right || left.includes(right) || right.includes(left);
}

export function FinishCooking({ ingredientNames, open, onClose }: Props) {
  const [items, setItems] = useState<PantryItem[] | null>(null);
  const [choices, setChoices] = useState<Record<string, Status>>({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const ingredientKey = ingredientNames.join("|");

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    listPantry()
      .then((rows) => {
        if (cancelled) return;
        const names = ingredientKey.split("|").filter(Boolean);
        const used = rows.filter((row) => names.some((name) => matches(row.name, name)));
        setItems(used);
        setChoices(Object.fromEntries(used.map((row) => [row.id, "enough" as Status])));
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      });
    return () => {
      cancelled = true;
    };
  }, [open, ingredientKey]);

  if (!open) return null;

  async function save() {
    const updates = Object.entries(choices).map(([pantry_item_id, new_status]) => ({ pantry_item_id, new_status }));
    if (updates.length === 0) {
      onClose();
      return;
    }
    setSaving(true);
    setError("");
    try {
      const result = await postCookUpdate(updates);
      const changed = result.updated.length + result.removed.length;
      setNotice(changed ? "Pantry updated." : "Nothing in the pantry matched these ingredients.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update the pantry.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-40 flex items-end justify-center bg-ink/40 sm:items-center sm:p-6">
      <div
        role="dialog"
        aria-labelledby="finish-title"
        className="max-h-[88dvh] w-full max-w-lg overflow-y-auto rounded-t-3xl bg-paper px-4 pb-[calc(1.25rem+env(safe-area-inset-bottom))] pt-4 sm:rounded-3xl"
      >
        <h2 id="finish-title" className="font-serif text-3xl">
          Update ingredients used?
        </h2>
        <p className="mt-1 text-sm text-muted">Only pantry items that match this recipe are listed.</p>
        {error ? (
          <p role="alert" className="mt-3 text-sm text-[#9a3412]">
            {error}
          </p>
        ) : null}
        {notice ? <p className="mt-3 text-sm font-semibold text-herb">{notice}</p> : null}
        {items === null && !error ? <p className="mt-4 text-muted">Matching the pantry…</p> : null}
        {items && items.length === 0 ? <p className="mt-4 text-muted">None of these ingredients are in the pantry yet.</p> : null}
        <ul className="mt-4 space-y-3">
          {items?.map((item) => (
            <li key={item.id} className="rounded-2xl bg-card p-3 ring-1 ring-black/5">
              <p className="font-semibold">{item.name}</p>
              <div className="mt-2 flex flex-wrap gap-2">
                {(
                  [
                    ["enough", "Still enough"],
                    ["low", "Running low"],
                    ["out", "Used up"],
                  ] as const
                ).map(([status, label]) => (
                  <button
                    key={status}
                    type="button"
                    aria-pressed={choices[item.id] === status}
                    onClick={() => setChoices((current) => ({ ...current, [item.id]: status }))}
                    className={`h-10 rounded-full px-3 text-sm font-semibold ${
                      choices[item.id] === status ? "bg-herb text-white" : "bg-[#efeae2]"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </li>
          ))}
        </ul>
        <div className="mt-4 flex gap-2">
          <button type="button" onClick={onClose} className="h-12 flex-1 rounded-2xl bg-card font-semibold ring-1 ring-black/10">
            {notice ? "Done" : "Cancel"}
          </button>
          {!notice ? (
            <button
              type="button"
              onClick={save}
              disabled={saving || !items?.length}
              className="h-12 flex-[2] rounded-2xl bg-herb font-semibold text-white disabled:opacity-50"
            >
              {saving ? "Saving…" : "Update pantry"}
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
