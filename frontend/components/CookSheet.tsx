"use client";

import { useEffect, useRef, useState } from "react";
import { cookConfirm, cookPreview, undoCookEvent } from "@/lib/api";
import type { MealPlanResult } from "@/lib/pantry";
import { calculateRemaining } from "@/lib/quantity";
import { useToast } from "./ToastProvider";

type Props = {
  recipeId?: string;
  recipeTitle: string;
  ingredients: { name: string; quantity?: string | null; unit?: string | null; role?: string }[];
  recipeServings?: number | null;
  chosenServings?: number | null;
  open: boolean;
  onClose: () => void;
};

type EditableCookLine = {
  pantry_item_id: string;
  skip: boolean;
  usage_quantity: string;
  usage_unit: string;
  expected_quantity: string | null;
  approximate_status: "unchanged" | "enough" | "low" | "out";
};

export function CookSheet({
  recipeTitle,
  ingredients,
  recipeServings,
  chosenServings,
  open,
  onClose,
}: Props) {
  const { toast } = useToast();
  const [plan, setPlan] = useState<MealPlanResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [lastEventId, setLastEventId] = useState<string | null>(null);
  const [undoing, setUndoing] = useState(false);
  const [notice, setNotice] = useState("");
  const [cookEventId, setCookEventId] = useState(() => crypto.randomUUID());
  const [linesState, setLinesState] = useState<EditableCookLine[]>([]);
  const submitLockRef = useRef(false);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    queueMicrotask(() => {
      if (!cancelled) {
        setLoading(true);
        setError("");
        setNotice("");
        setLastEventId(null);
        setCookEventId(crypto.randomUUID());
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
              usage_quantity: l.unit_mismatch ? "" : l.proposed_usage || "",
              usage_unit: l.proposed_unit || l.available_unit || l.required_unit || "",
              expected_quantity: l.available_quantity,
              approximate_status: "unchanged",
            })),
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
    if (submitLockRef.current) return;
    submitLockRef.current = true;
    setConfirming(true);
    setError("");
    try {
      const activeLines = linesState.flatMap((line, index) => {
        if (!line.pantry_item_id) return [];
        const planLine = plan?.lines[index];
        const exact = planLine?.tracking_mode === "exact";
        const hasUsage = Boolean(line.usage_quantity.trim());
        const remainingCheck =
          exact && !line.skip && hasUsage && planLine
            ? calculateRemaining(
                planLine.available_quantity,
                planLine.available_unit,
                line.usage_quantity,
                line.usage_unit,
              )
            : null;
        const clampedToZero = Boolean(
          remainingCheck?.shortfall && planLine?.available_quantity && planLine?.available_unit,
        );
        return [
          {
            pantry_item_id: line.pantry_item_id,
            skip: line.skip,
            usage_quantity:
              !exact || line.skip || !hasUsage
                ? null
                : clampedToZero
                  ? planLine!.available_quantity!
                  : line.usage_quantity.trim(),
            usage_unit:
              !exact || line.skip || !hasUsage
                ? null
                : clampedToZero
                  ? planLine!.available_unit!
                  : line.usage_unit || null,
            expected_quantity: exact ? line.expected_quantity : null,
            approximate_status:
              line.skip || (exact && hasUsage) ? ("unchanged" as const) : line.approximate_status,
          },
        ];
      });

      const res = await cookConfirm(cookEventId, activeLines);
      const resolvedEventId = res.cook_event_id || res.event_id || cookEventId;
      setLastEventId(resolvedEventId);
      setNotice("Pantry stock updated.");
      toast("Pantry deductions saved. Tap Undo in the sheet if needed.", "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to update pantry stock.";
      setError(msg);
      toast(msg, "error");
    } finally {
      setConfirming(false);
      submitLockRef.current = false;
    }
  }

  async function handleUndo() {
    if (!lastEventId || submitLockRef.current) return;
    submitLockRef.current = true;
    setUndoing(true);
    setError("");
    try {
      await undoCookEvent(lastEventId);
      setLastEventId(null);
      setNotice("Pantry deduction undone — previous quantities restored.");
      toast("Restored previous pantry quantities.", "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not undo pantry update.";
      setError(msg);
      toast(msg, "error");
    } finally {
      setUndoing(false);
      submitLockRef.current = false;
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 p-0 sm:items-center sm:p-6">
      <div
        role="dialog"
        aria-labelledby="cook-sheet-title"
        className="max-h-[92dvh] w-full max-w-xl overflow-y-auto rounded-t-3xl bg-paper px-4 pb-0 pt-4 sm:rounded-3xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="cook-sheet-title" className="font-serif text-3xl">
              Cook: {recipeTitle}
            </h2>
            <p className="mt-1 text-sm text-muted">
              Preview current → projected stock before committing deductions.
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
          <p role="alert" className="mt-3 rounded-2xl bg-[#fef2f2] px-3.5 py-2.5 text-sm text-[#9a3412]">
            {error}
          </p>
        ) : null}

        {notice ? (
          <div className="mt-3 flex items-center justify-between gap-3 rounded-2xl bg-[#e6f4ea] px-4 py-3 text-sm text-[#137333]">
            <span className="font-medium">{notice}</span>
            {lastEventId ? (
              <button
                type="button"
                onClick={handleUndo}
                disabled={undoing}
                className="shrink-0 rounded-xl bg-white/80 px-3 py-1.5 font-semibold text-[#137333] ring-1 ring-[#137333]/20 hover:bg-white disabled:opacity-50"
              >
                {undoing ? "Undoing…" : "Undo"}
              </button>
            ) : null}
          </div>
        ) : null}

        {loading ? <p className="mt-6 text-muted">Calculating deduction preview…</p> : null}

        {plan && !notice ? (
          <div className="mt-4 space-y-3">
            <ul className="space-y-3">
              {plan.lines.map((line, idx) => {
                const state = linesState[idx];
                if (!state) return null;
                const isExact = line.tracking_mode === "exact";
                const remainingInfo =
                  isExact && state.usage_quantity.trim()
                    ? calculateRemaining(
                        line.available_quantity,
                        line.available_unit,
                        state.usage_quantity,
                        state.usage_unit,
                      )
                    : null;

                const currentLabel =
                  line.current_stock ||
                  (line.available_quantity
                    ? `${line.available_quantity} ${line.available_unit || ""}`.trim()
                    : line.stock_status
                      ? line.stock_status.charAt(0).toUpperCase() + line.stock_status.slice(1)
                      : "Unknown");

                const projectedLabel = remainingInfo
                  ? remainingInfo.isOut
                    ? `0 ${remainingInfo.unit} · Out`
                    : `${remainingInfo.remaining} ${remainingInfo.unit}`
                  : state.approximate_status !== "unchanged"
                    ? state.approximate_status === "out"
                      ? "Used up (Out)"
                      : state.approximate_status === "low"
                        ? "Running low"
                        : "Still enough"
                    : line.projected_stock || currentLabel;

                return (
                  <li
                    key={line.ingredient}
                    className={`rounded-2xl p-3 ring-1 ${
                      state.skip ? "bg-[#f6f1e8] opacity-60 ring-black/5" : "bg-card ring-black/5"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-base font-semibold">{line.ingredient}</span>
                          {line.unit_mismatch ? (
                            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
                              Unit mismatch
                            </span>
                          ) : null}
                          {!line.unit_mismatch && line.unspecified_quantity ? (
                            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
                              Confirm amount used
                            </span>
                          ) : null}
                          {!line.unit_mismatch && !line.unspecified_quantity && line.unknown_quantity ? (
                            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
                              Unknown quantity
                            </span>
                          ) : null}
                          {!state.skip && remainingInfo?.shortfall && remainingInfo.shortfallUnit ? (
                            <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-semibold text-rose-900">
                              Short by {remainingInfo.shortfall} {remainingInfo.shortfallUnit} — stock will drop to 0
                            </span>
                          ) : null}
                        </div>

                        <div className="mt-1 text-xs text-muted">
                          {line.pantry_item_id ? (
                            <span>
                              Stock:{" "}
                              <strong className="font-semibold text-ink">{currentLabel}</strong>
                              {!state.skip ? (
                                <>
                                  {" → "}
                                  <strong className="font-semibold text-herb">{projectedLabel}</strong>
                                </>
                              ) : null}
                            </span>
                          ) : (
                            <span className="text-[#9a3412]">Not in pantry</span>
                          )}
                        </div>

                        {line.unit_mismatch ? (
                          <p className="mt-1 text-xs text-amber-900">{line.detail}</p>
                        ) : null}
                        {line.unit_mismatch && line.spice_estimate ? (
                          <button
                            type="button"
                            onClick={() => {
                              const est = line.spice_estimate!;
                              setLinesState((prev) =>
                                prev.map((s, i) =>
                                  i === idx
                                    ? {
                                        ...s,
                                        skip: false,
                                        usage_quantity: est.grams,
                                        usage_unit: est.unit,
                                        approximate_status: "unchanged",
                                      }
                                    : s,
                                ),
                              );
                            }}
                            className="mt-1.5 inline-flex items-center rounded-full bg-[#e7f3ef] px-2.5 py-1 text-xs font-semibold text-herb ring-1 ring-herb/20 hover:bg-[#d7ebe4]"
                          >
                            {line.spice_estimate.label}
                          </button>
                        ) : null}
                      </div>

                      {line.pantry_item_id ? (
                        <label className="flex cursor-pointer items-center gap-1.5 text-xs font-semibold">
                          <input
                            type="checkbox"
                            checked={state.skip}
                            onChange={(e) => {
                              const checked = e.target.checked;
                              setLinesState((prev) =>
                                prev.map((s, i) => (i === idx ? { ...s, skip: checked } : s)),
                              );
                            }}
                            className="h-4 w-4 accent-herb"
                          />
                          Skip
                        </label>
                      ) : null}
                    </div>

                    {!state.skip && line.pantry_item_id ? (
                      <div className="mt-2 border-t border-black/5 pt-2">
                        {isExact ? (
                          <div className="space-y-2">
                            <div className="flex items-center gap-2">
                              <span className="text-xs font-medium text-muted">
                                {line.unit_mismatch
                                  ? `Enter amount used (${state.usage_unit}):`
                                  : line.unspecified_quantity
                                    ? `Confirm amount used (${state.usage_unit}):`
                                    : "Usage:"}
                              </span>
                              <input
                                type="text"
                                inputMode="decimal"
                                placeholder={line.unit_mismatch || line.unspecified_quantity ? "Optional" : "0"}
                                value={state.usage_quantity}
                                onChange={(e) => {
                                  const val = e.target.value;
                                  setLinesState((prev) =>
                                    prev.map((s, i) =>
                                      i === idx
                                        ? { ...s, usage_quantity: val, approximate_status: "unchanged" }
                                        : s,
                                    ),
                                  );
                                }}
                                className="h-9 w-24 rounded-xl bg-[#f6f1e8] px-2 text-sm font-medium outline-none ring-1 ring-transparent focus:ring-herb"
                              />
                              <span className="text-xs font-semibold">{state.usage_unit}</span>
                            </div>

                            {(line.unit_mismatch || line.unspecified_quantity) && !state.usage_quantity.trim() ? (
                              <div className="flex flex-wrap gap-1.5">
                                {(
                                  [
                                    ["unchanged", "Leave unchanged"],
                                    ["low", "Mark running low"],
                                    ["out", "Mark used up"],
                                  ] as const
                                ).map(([val, label]) => (
                                  <button
                                    key={val}
                                    type="button"
                                    onClick={() => {
                                      setLinesState((prev) =>
                                        prev.map((s, i) =>
                                          i === idx ? { ...s, approximate_status: val } : s,
                                        ),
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
                            ) : null}
                          </div>
                        ) : (
                          <div>
                            <span className="mb-1.5 block text-xs font-medium text-muted">
                              Confirm status after cooking:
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
                                        i === idx ? { ...s, approximate_status: val } : s,
                                      ),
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

            <div className="sticky bottom-0 -mx-4 mt-4 flex gap-2 border-t border-black/5 bg-paper/95 px-4 pb-[calc(1rem+env(safe-area-inset-bottom))] pt-3 backdrop-blur-md">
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
          <div className="sticky bottom-0 -mx-4 mt-4 border-t border-black/5 bg-paper/95 px-4 pb-[calc(1rem+env(safe-area-inset-bottom))] pt-3 backdrop-blur-md">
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
