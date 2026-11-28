"use client";

import { useEffect, useState } from "react";
import { cookConfirm, cookPreview, cookUndo } from "@/lib/api";
import type { MealPlanResult } from "@/lib/pantry";
import { calculateRemaining } from "@/lib/quantity";

type Props = {
  recipeId?: string;
  recipeTitle: string;
  ingredients: { name: string; quantity?: string | null; unit?: string | null; role?: string }[];
  recipeServings?: number | null;
  chosenServings?: number | null;
  open: boolean;
  onClose: () => void;
};

export function CookSheet({
  recipeTitle,
  ingredients,
  recipeServings,
  chosenServings,
  open,
  onClose,
}: Props) {
  const [plan, setPlan] = useState<MealPlanResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [lastEventId, setLastEventId] = useState<string | null>(null);
  const [undoing, setUndoing] = useState(false);
  const [notice, setNotice] = useState("");
  const [idempotencyKey] = useState(() => crypto.randomUUID());

  // Editable lines state
  const [linesState, setLinesState] = useState<
    {
      pantry_item_id: string;
      skip: boolean;
      usage_quantity: string;
      usage_unit: string;
      expected_quantity: string | null;
      approximate_status: "unchanged" | "enough" | "low" | "out";
    }[]
  >([]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    queueMicrotask(() => {
      if (!cancelled) {
        setLoading(true);
        setError("");
        setNotice("");
        setLastEventId(null);
      }
    });

    cookPreview(ingredients, recipeServings, chosenServings)
      .then((res) => {
        if (!cancelled) {
          setPlan(res);
          setLinesState(
            res.lines.map((l) => ({
              pantry_item_id: l.pantry_item_id || "",
              skip: !l.pantry_item_id,
              usage_quantity: l.proposed_usage || l.required_quantity || "",
              usage_unit: l.proposed_unit || l.required_unit || "",
              expected_quantity: l.available_quantity,
              approximate_status: "unchanged",
            }))
          );
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to prepare cook plan.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [open, ingredients, recipeServings, chosenServings]);

  if (!open) return null;

  async function handleConfirm() {
    setConfirming(true);
    setError("");
    try {
      const activeLines = linesState.flatMap((line, index) => {
        if (!line.pantry_item_id) return [];
        const exact = plan?.lines[index]?.tracking_mode === "exact";
        return [
          {
            pantry_item_id: line.pantry_item_id,
            skip: line.skip,
            usage_quantity: !exact || line.skip ? null : line.usage_quantity || null,
            usage_unit: !exact || line.skip ? null : line.usage_unit || null,
            expected_quantity: exact ? line.expected_quantity : null,
            approximate_status: exact ? ("unchanged" as const) : line.approximate_status,
          },
        ];
      });

      const res = await cookConfirm(idempotencyKey, activeLines);
      setLastEventId(res.event_id);
      setNotice("Pantry stock updated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update pantry stock.");
    } finally {
      setConfirming(false);
    }
  }

  async function handleUndo() {
    if (!lastEventId) return;
    setUndoing(true);
    setError("");
    try {
      await cookUndo(lastEventId);
      setLastEventId(null);
      setNotice("Pantry deduction undone.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not undo pantry update.");
    } finally {
      setUndoing(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 p-0 sm:items-center sm:p-6">
      <div
        role="dialog"
        aria-labelledby="cook-sheet-title"
        className="max-h-[92dvh] w-full max-w-xl overflow-y-auto rounded-t-3xl bg-paper px-4 pb-[calc(1.5rem+env(safe-area-inset-bottom))] pt-4 sm:rounded-3xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="cook-sheet-title" className="font-serif text-3xl">
              Cook: {recipeTitle}
            </h2>
            <p className="mt-1 text-sm text-muted">
              Review what was used before updating your pantry.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-sm font-semibold text-muted hover:text-ink"
          >
            Close
          </button>
        </div>

        {error ? (
          <p role="alert" className="mt-3 text-sm text-[#9a3412]">
            {error}
          </p>
        ) : null}

        {notice ? (
          <div className="mt-3 flex items-center justify-between rounded-2xl bg-[#e6f4ea] px-4 py-3 text-sm text-[#137333]">
            <span className="font-medium">{notice}</span>
            {lastEventId ? (
              <button
                type="button"
                onClick={handleUndo}
                disabled={undoing}
                className="underline font-semibold text-[#137333] hover:opacity-80"
              >
                {undoing ? "Undoing…" : "Undo pantry update"}
              </button>
            ) : null}
          </div>
        ) : null}

        {loading ? <p className="mt-6 text-muted">Calculating quantities…</p> : null}

        {plan && !notice ? (
          <div className="mt-4 space-y-3">
            <ul className="space-y-3">
              {plan.lines.map((line, idx) => {
                const state = linesState[idx];
                if (!state) return null;
                const isExact = line.tracking_mode === "exact";
                const remainingInfo = isExact
                  ? calculateRemaining(line.available_quantity, line.available_unit, state.usage_quantity, state.usage_unit)
                  : null;

                return (
                  <li
                    key={line.ingredient}
                    className={`rounded-2xl p-3 ring-1 ${
                      state.skip ? "bg-[#f6f1e8] opacity-60 ring-black/5" : "bg-card ring-black/5"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <span className="font-semibold text-base">{line.ingredient}</span>
                        <div className="text-xs text-muted">
                          {line.pantry_item_id ? (
                            <span>
                              Available:{" "}
                              <strong className="text-ink font-semibold">
                                {line.available_quantity
                                  ? `${line.available_quantity} ${line.available_unit || ""}`.trim()
                                  : line.stock_status
                                  ? line.stock_status.charAt(0).toUpperCase() + line.stock_status.slice(1)
                                  : "Enough"}
                              </strong>
                            </span>
                          ) : (
                            <span className="text-[#9a3412]">Not in pantry</span>
                          )}
                        </div>
                      </div>

                      {line.pantry_item_id ? (
                        <label className="flex items-center gap-1.5 text-xs font-semibold cursor-pointer">
                          <input
                            type="checkbox"
                            checked={state.skip}
                            onChange={(e) => {
                              const checked = e.target.checked;
                              setLinesState((prev) =>
                                prev.map((s, i) => (i === idx ? { ...s, skip: checked } : s))
                              );
                            }}
                            className="h-4 w-4 accent-herb"
                          />
                          Skip
                        </label>
                      ) : null}
                    </div>

                    {!state.skip && line.pantry_item_id ? (
                      <div className="mt-2 pt-2 border-t border-black/5">
                        {isExact ? (
                          <div className="space-y-1.5">
                            <div className="flex items-center gap-2">
                              <span className="text-xs font-medium text-muted">Usage:</span>
                              <input
                                type="text"
                                inputMode="decimal"
                                value={state.usage_quantity}
                                onChange={(e) => {
                                  const val = e.target.value;
                                  setLinesState((prev) =>
                                    prev.map((s, i) => (i === idx ? { ...s, usage_quantity: val } : s))
                                  );
                                }}
                                className="h-9 w-24 rounded-xl bg-[#f6f1e8] px-2 text-sm font-medium outline-none ring-1 ring-transparent focus:ring-herb"
                              />
                              <span className="text-xs font-semibold">{state.usage_unit}</span>
                            </div>

                            {remainingInfo ? (
                              <div className="flex items-center gap-1.5 text-xs">
                                <span className="text-muted">Remaining:</span>
                                {remainingInfo.isOut ? (
                                  <span className="font-semibold text-[#9a3412]">
                                    0 {remainingInfo.unit} · Will be marked Out
                                  </span>
                                ) : (
                                  <span className="font-semibold text-herb">
                                    {remainingInfo.remaining} {remainingInfo.unit}
                                  </span>
                                )}
                              </div>
                            ) : null}
                          </div>
                        ) : (
                          <div>
                            <span className="text-xs font-medium text-muted block mb-1.5">
                              Status after cooking:
                            </span>
                            <div className="flex flex-wrap gap-1.5">
                              {(
                                [
                                  ["unchanged", "Unchanged"],
                                  ["enough", "Still enough"],
                                  ["low", "Running low"],
                                  ["out", "Used up"],
                                ] as const
                              ).map(([val, label]) => (
                                <button
                                  key={val}
                                  type="button"
                                  onClick={() => {
                                    setLinesState((prev) =>
                                      prev.map((s, i) =>
                                        i === idx ? { ...s, approximate_status: val } : s
                                      )
                                    );
                                  }}
                                  className={`h-8 rounded-full px-2.5 text-xs font-semibold ${
                                    state.approximate_status === val
                                      ? "bg-herb text-white"
                                      : "bg-[#efeae2] text-ink"
                                  }`}
                                >
                                  {label}
                                </button>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    ) : null}
                  </li>
                );
              })}
            </ul>

            <div className="mt-4 flex gap-2">
              <button
                type="button"
                onClick={onClose}
                className="h-12 flex-1 rounded-2xl bg-card font-semibold ring-1 ring-black/10"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirm}
                disabled={confirming}
                className="h-12 flex-[2] rounded-2xl bg-herb font-semibold text-white disabled:opacity-50"
              >
                {confirming ? "Updating pantry…" : "Confirm pantry update"}
              </button>
            </div>
          </div>
        ) : null}

        {notice ? (
          <div className="mt-4">
            <button
              type="button"
              onClick={onClose}
              className="h-12 w-full rounded-2xl bg-herb font-semibold text-white"
            >
              Done
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
