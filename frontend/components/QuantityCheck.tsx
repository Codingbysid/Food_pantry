"use client";

import { useEffect, useState } from "react";
import { addDeficitsToShopping, quantityCheck } from "@/lib/api";
import {
  isNonPurchasableItem,
  isOptionalRecipeItem,
  type MealPlanResult,
  type PlanMealLine,
} from "@/lib/pantry";

type Props = {
  recipeId: string;
  ingredients: { name: string; quantity?: string | null; unit?: string | null; role?: string }[];
  recipeServings?: number | null;
  chosenServings?: number | null;
  onServingsChange?: (servings: number) => void;
};

function isShoppingCandidate(line: PlanMealLine): boolean {
  if (line.non_purchasable || isNonPurchasableItem(line.ingredient)) return false;
  return line.state === "short" || line.state === "missing";
}

function defaultChecked(line: PlanMealLine): boolean {
  if (typeof line.default_selected_for_shopping === "boolean") {
    return line.default_selected_for_shopping;
  }
  const optional = line.is_optional || isOptionalRecipeItem(line.ingredient, line.role);
  return !optional && !line.swap_with;
}

export function QuantityCheck({
  recipeId,
  ingredients,
  recipeServings = 2,
  chosenServings = 2,
  onServingsChange,
}: Props) {
  const servings = chosenServings || recipeServings || 2;
  const [plan, setPlan] = useState<MealPlanResult | null>(null);
  const [selectedMap, setSelectedMap] = useState<Record<string, boolean>>({});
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
        if (cancelled) return;
        setPlan(res);
        const defaults: Record<string, boolean> = {};
        for (const line of res.lines) {
          if (isShoppingCandidate(line)) {
            defaults[line.ingredient] = defaultChecked(line);
          }
        }
        setSelectedMap(defaults);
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

  const candidates = plan?.lines.filter(isShoppingCandidate) ?? [];
  const selectedCandidates = candidates.filter((line) => Boolean(selectedMap[line.ingredient]));

  async function handleAddDeficits() {
    if (!selectedCandidates.length) return;
    setAddingToShopping(true);
    setAddedNotice("");
    setError("");
    try {
      const lines = selectedCandidates.map((d) => ({
        name: d.ingredient,
        role: d.role,
        selected: true,
        required_quantity: d.shortfall_quantity || d.required_quantity,
        required_unit: d.shortfall_unit || d.required_unit,
        purchase_quantity: d.shortfall_quantity || d.required_quantity,
        purchase_unit: d.shortfall_unit || d.required_unit,
      }));
      await addDeficitsToShopping(recipeId, servings, lines);
      setAddedNotice(`Added ${lines.length} item${lines.length === 1 ? "" : "s"} to shopping list.`);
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
          <div className="flex items-center gap-2 rounded-2xl bg-[#f6f1e8] px-2 py-1">
            <button
              type="button"
              disabled={servings <= 1}
              onClick={() => onServingsChange(Math.max(1, servings - 1))}
              className="h-7 w-7 rounded-full bg-white text-sm font-bold shadow-sm disabled:opacity-40"
            >
              −
            </button>
            <span className="px-1 text-xs font-semibold">{servings} serv</span>
            <button
              type="button"
              onClick={() => onServingsChange(servings + 1)}
              className="h-7 w-7 rounded-full bg-white text-sm font-bold shadow-sm"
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
        <div className="mt-3 space-y-3">
          <ul className="divide-y divide-black/5 text-sm">
            {plan.lines.map((line) => {
              const nonPurchasable = line.non_purchasable || isNonPurchasableItem(line.ingredient);
              const optional = line.is_optional || isOptionalRecipeItem(line.ingredient, line.role);

              let badgeBg = "bg-herb/15 text-herb";
              let badgeText = "Enough";
              if (nonPurchasable) {
                badgeBg = "bg-black/5 text-muted";
                badgeText = "Not needed to buy";
              } else if (line.swap_with) {
                badgeBg = "bg-amber-100 text-amber-900";
                badgeText = `Swap: ${line.swap_with}`;
              } else if (line.state === "unit_mismatch" || line.unit_mismatch) {
                badgeBg = "bg-amber-100 text-amber-900";
                badgeText = "Unit mismatch";
              } else if (line.state === "unspecified_quantity" || line.unspecified_quantity) {
                badgeBg = "bg-[#ea580c]/15 text-[#ea580c]";
                badgeText = "Confirm amount used";
              } else if (line.state === "unknown_quantity" || line.state === "check") {
                badgeBg = "bg-[#ea580c]/15 text-[#ea580c]";
                badgeText = "Check amount";
              } else if (line.state === "short") {
                badgeBg = "bg-[#9a3412]/15 text-[#9a3412]";
                badgeText = `Short (${line.shortfall_quantity} ${line.shortfall_unit})`;
              } else if (line.state === "missing") {
                badgeBg = optional ? "bg-black/5 text-muted" : "bg-[#9a3412]/15 text-[#9a3412]";
                badgeText = optional ? "Optional · Missing" : "Missing";
              }

              return (
                <li key={line.ingredient} className="flex items-center justify-between gap-2 py-2">
                  <div className="min-w-0 flex-1">
                    <span className="font-medium">{line.ingredient}</span>
                    <span className="ml-2 text-xs text-muted">
                      {line.required_quantity ? `${line.required_quantity} ${line.required_unit || ""}` : ""}
                    </span>
                  </div>
                  <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ${badgeBg}`}>
                    {badgeText}
                  </span>
                </li>
              );
            })}
          </ul>

          {candidates.length > 0 ? (
            <div className="space-y-2 rounded-2xl bg-[#f6f1e8] p-3">
              <p className="text-xs font-semibold uppercase tracking-wider text-muted">
                Choose items to add to shopping list
              </p>
              <ul className="space-y-1.5">
                {candidates.map((line) => {
                  const optional = line.is_optional || isOptionalRecipeItem(line.ingredient, line.role);
                  const checked = Boolean(selectedMap[line.ingredient]);
                  return (
                    <li key={line.ingredient} className="flex items-center justify-between gap-2 text-xs">
                      <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) =>
                            setSelectedMap((prev) => ({ ...prev, [line.ingredient]: e.target.checked }))
                          }
                          className="h-4 w-4 accent-herb"
                        />
                        <span className="truncate font-medium text-ink">{line.ingredient}</span>
                        {optional ? (
                          <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-muted">
                            Optional
                          </span>
                        ) : null}
                        {line.swap_with ? (
                          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900">
                            Have {line.swap_with}
                          </span>
                        ) : null}
                      </label>
                      {line.shortfall_quantity || line.required_quantity ? (
                        <span className="shrink-0 text-muted">
                          {line.shortfall_quantity || line.required_quantity}{" "}
                          {line.shortfall_unit || line.required_unit || ""}
                        </span>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
              <button
                type="button"
                onClick={handleAddDeficits}
                disabled={addingToShopping || selectedCandidates.length === 0}
                className="mt-1 h-10 w-full rounded-2xl bg-herb text-xs font-semibold text-white transition-opacity disabled:opacity-50"
              >
                {addingToShopping
                  ? "Adding…"
                  : selectedCandidates.length === 0
                    ? "Select items above to add"
                    : `Add selected to shopping list (${selectedCandidates.length})`}
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
