"use client";

import { useRef, useState } from "react";
import { addStock, setRemainingStock } from "@/lib/api";
import type { PantryItem } from "@/lib/pantry";
import { UNITS } from "@/lib/quantity";
import { useToast } from "./ToastProvider";

type Mode = "add" | "set";

type Props = {
  item: PantryItem;
  mode: Mode;
  onClose: () => void;
  onSuccess: (updated: PantryItem) => void;
};

export function StockSheet({ item, mode, onClose, onSuccess }: Props) {
  const [quantity, setQuantity] = useState(
    mode === "set" && item.quantity !== undefined && item.quantity !== null
      ? String(item.quantity)
      : ""
  );
  const [unit, setUnit] = useState<string>(item.unit || "g");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState("");
  const submitLockRef = useRef(false);
  const { toast } = useToast();

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (submitLockRef.current || isSubmitting) return;
    if (!quantity.trim()) {
      setError("Please enter an amount.");
      return;
    }
    submitLockRef.current = true;
    setIsSubmitting(true);
    setError("");
    try {
      let res: PantryItem;
      if (mode === "add") {
        res = await addStock(item.id, quantity.trim(), unit);
      } else {
        res = await setRemainingStock(item.id, quantity.trim(), unit);
      }
      toast(`Updated ${res.name} (${res.quantity_label || `${res.quantity} ${res.unit}`}).`, "success");
      onSuccess(res);
      onClose();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to update stock.";
      setError(msg);
      toast(msg, "error");
    } finally {
      submitLockRef.current = false;
      setIsSubmitting(false);
    }
  }

  const title = mode === "add" ? `Add stock to ${item.name}` : `Set remaining amount for ${item.name}`;

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 p-0 sm:items-center sm:p-6">
      <div
        role="dialog"
        aria-labelledby="stock-sheet-title"
        className="max-h-[90dvh] w-full max-w-md overflow-y-auto rounded-t-3xl bg-paper px-4 pb-[calc(2rem+env(safe-area-inset-bottom))] pt-4 sm:rounded-3xl"
      >
        <div className="flex items-start justify-between gap-3">
          <h2 id="stock-sheet-title" className="font-serif text-2xl">
            {title}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="text-sm font-semibold text-muted hover:text-ink"
          >
            Cancel
          </button>
        </div>

        {error ? (
          <p role="alert" className="mt-2 text-sm text-[#9a3412]">
            {error}
          </p>
        ) : null}

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <div>
            <label className="text-xs font-semibold uppercase tracking-wider text-muted">
              {mode === "add" ? "Amount to add" : "Remaining amount"}
            </label>
            <div className="mt-1 flex gap-2">
              <input
                type="text"
                inputMode="decimal"
                pattern="[0-9]*[.]?[0-9]*"
                autoFocus
                value={quantity}
                onChange={(e) => setQuantity(e.target.value)}
                placeholder="e.g. 500"
                className="h-12 flex-1 rounded-2xl bg-[#f6f1e8] px-3 text-lg font-medium outline-none ring-1 ring-transparent focus:ring-herb"
              />
              <select
                value={unit}
                onChange={(e) => setUnit(e.target.value)}
                className="h-12 rounded-2xl bg-[#f6f1e8] px-3 font-semibold text-ink outline-none"
              >
                {UNITS.map((u) => (
                  <option key={u} value={u}>
                    {u}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="flex gap-2 pt-2">
            <button
              type="button"
              disabled={isSubmitting}
              onClick={onClose}
              className="h-12 flex-1 rounded-2xl bg-card font-semibold ring-1 ring-black/10 disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="h-12 flex-1 rounded-2xl bg-herb font-semibold text-white disabled:opacity-60"
            >
              {isSubmitting ? "Saving…" : mode === "add" ? "Add stock" : "Set remaining"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
