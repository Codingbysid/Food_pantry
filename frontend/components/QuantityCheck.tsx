"use client";

import { useEffect, useState } from "react";
import { addDeficitsToShopping, quantityCheck } from "@/lib/api";
import type { MealPlanResult } from "@/lib/pantry";

type Props = {
  recipeId: string;
  ingredients: { name: string; quantity?: string | null; unit?: string | null; role?: string }[];
  recipeServings?: number | null;
  chosenServings?: number | null;
  onServingsChange?: (servings: number) => void;
};

export function QuantityCheck({
  recipeId,
  ingredients,
  recipeServings = 2,
  chosenServings = 2,
  onServingsChange,
}: Props) {
  const servings = chosenServings || recipeServings || 2;
  const [plan, setPlan] = useState<MealPlanResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [addingToShopping, setAddingToShopping] = useState(false);
  const [addedNotice, setAddedNotice] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    queueMicrotask(() => {
      if (!cancelled) {
        setLoading(true);
        setError("");
      }
    });
    quantityCheck(ingredients, recipeServings, servings)
      .then((res) => {
        if (!cancelled) setPlan(res);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to check quantities.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [ingredients, recipeServings, servings]);

  const deficits = plan?.lines.filter((l) => l.state === "short" || l.state === "missing") || [];

  async function handleAddDeficits() {
    if (!deficits.length) return;
    setAddingToShopping(true);
    setAddedNotice("");
    setError("");
    try {
      const lines = deficits.map((d) => ({
        name: d.ingredient,
        required_quantity: d.shortfall_quantity || d.required_quantity,
        required_unit: d.shortfall_unit || d.required_unit,
        purchase_quantity: d.shortfall_quantity || d.required_quantity,
        purchase_unit: d.shortfall_unit || d.required_unit,
      }));
      await addDeficitsToShopping(recipeId, servings, lines);
      setAddedNotice(`Added ${lines.length} deficit items to shopping list.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add items to shopping list.");
    } finally {
      setAddingToShopping(false);
    }
  }

  return (
    <div className="rounded-3xl bg-card p-4 ring-1 ring-black/5">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted">
            Quantity Check
          </h2>
          <p className="text-xs text-muted">
            {plan?.ready ? "All required ingredients are stocked." : "Review amounts on hand."}
          </p>
        </div>

        {onServingsChange ? (
          <div className="flex items-center gap-2 bg-[#f6f1e8] rounded-2xl px-2 py-1">
            <button
              type="button"
              disabled={servings <= 1}
              onClick={() => onServingsChange(Math.max(1, servings - 1))}
              className="h-7 w-7 rounded-full bg-white font-bold text-sm shadow-sm disabled:opacity-40"
            >
              −
            </button>
            <span className="text-xs font-semibold px-1">{servings} serv</span>
            <button
              type="button"
              onClick={() => onServingsChange(servings + 1)}
              className="h-7 w-7 rounded-full bg-white font-bold text-sm shadow-sm"
            >
              +
            </button>
          </div>
        ) : null}
      </div>

      {loading ? <p className="mt-3 text-xs text-muted">Checking stock…</p> : null}
      {error ? <p className="mt-2 text-xs text-[#9a3412]">{error}</p> : null}
      {addedNotice ? <p className="mt-2 text-xs font-semibold text-herb">{addedNotice}</p> : null}

      {plan ? (
        <div className="mt-3 space-y-2">
          <ul className="divide-y divide-black/5 text-sm">
            {plan.lines.map((line) => {
              let badgeBg = "bg-herb/15 text-herb";
              let badgeText = "Enough";
              if (line.state === "short") {
                badgeBg = "bg-[#9a3412]/15 text-[#9a3412]";
                badgeText = `Short (${line.shortfall_quantity} ${line.shortfall_unit})`;
              } else if (line.state === "missing") {
                badgeBg = "bg-[#9a3412]/15 text-[#9a3412]";
                badgeText = "Missing";
              } else if (line.state === "check") {
                badgeBg = "bg-[#ea580c]/15 text-[#ea580c]";
                badgeText = "Check amount";
              }

              return (
                <li key={line.ingredient} className="py-2 flex items-center justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <span className="font-medium">{line.ingredient}</span>
                    <span className="text-xs text-muted ml-2">
                      {line.required_quantity ? `${line.required_quantity} ${line.required_unit || ""}` : ""}
                    </span>
                  </div>
                  <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold shrink-0 ${badgeBg}`}>
                    {badgeText}
                  </span>
                </li>
              );
            })}
          </ul>

          {deficits.length > 0 ? (
            <button
              type="button"
              onClick={handleAddDeficits}
              disabled={addingToShopping}
              className="mt-3 h-10 w-full rounded-2xl bg-[#efeae2] text-xs font-semibold hover:bg-black/10 transition-colors disabled:opacity-50"
            >
              {addingToShopping ? "Adding…" : `Add missing to shopping list (${deficits.length})`}
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
