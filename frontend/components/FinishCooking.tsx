"use client";

import { useEffect, useRef, useState } from "react";
import { cookConfirm, cookPreview, undoCookEvent } from "@/lib/api";
import type { MealPlanResult } from "@/lib/pantry";
import { calculateRemaining } from "@/lib/quantity";
import { useToast } from "./ToastProvider";

type Status = "unchanged" | "enough" | "low" | "out";

type Props = {
  ingredientNames: string[];
  ingredients?: { name: string; quantity?: string | null; unit?: string | null; role?: string }[];
  recipeServings?: number | null;
  chosenServings?: number | null;
  open: boolean;
  onClose: () => void;
};

type LineChoice = {
  pantry_item_id: string;
  usage_quantity: string;
  usage_unit: string;
  expected_quantity: string | null;
  approximate_status: Status;
};

export function FinishCooking({
  ingredientNames,
  ingredients,
  recipeServings = 2,
  chosenServings = 2,
  open,
  onClose,
}: Props) {
  const { toast } = useToast();
  const [plan, setPlan] = useState<MealPlanResult | null>(null);
  const [choices, setChoices] = useState<Record<string, LineChoice>>({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const [undoing, setUndoing] = useState(false);
  const [lastEventId, setLastEventId] = useState<string | null>(null);
  const [cookEventId, setCookEventId] = useState(() => crypto.randomUUID());
  const submitLockRef = useRef(false);
  const ingredientKey = ingredientNames.join("|");

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    queueMicrotask(() => {
      if (!cancelled) {
        setError("");
        setNotice("");
        setLastEventId(null);
        setCookEventId(crypto.randomUUID());
      }
    });

    const inputIngredients =
      ingredients && ingredients.length > 0
        ? ingredients
        : ingredientKey
            .split("|")
            .filter(Boolean)
            .map((name) => ({ name, quantity: null, unit: null, role: "core" }));

    cookPreview(inputIngredients, recipeServings, chosenServings)
      .then((res) => {
        if (cancelled) return;
        setPlan(res);
        const mapped: Record<string, LineChoice> = {};
        for (const line of res.lines) {
          if (!line.pantry_item_id) continue;
          mapped[line.pantry_item_id] = {
            pantry_item_id: line.pantry_item_id,
            usage_quantity: line.unit_mismatch ? "" : line.proposed_usage || "",
            usage_unit: line.proposed_unit || line.available_unit || line.required_unit || "",
            expected_quantity: line.available_quantity,
            approximate_status: "unchanged",
          };
        }
        setChoices(mapped);
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      });

    return () => {
      cancelled = true;
    };
  }, [open, ingredientKey, ingredients, recipeServings, chosenServings]);

  if (!open) return null;

  const matchedLines = (plan?.lines ?? []).filter((l) => Boolean(l.pantry_item_id));

  async function save() {
    if (submitLockRef.current) return;
    const linesPayload: Parameters<typeof cookConfirm>[1] = [];
    for (const line of matchedLines) {
      const id = line.pantry_item_id;
      if (!id) continue;
      const state = choices[id];
      if (!state) continue;
      const isExact = line.tracking_mode === "exact";
      const hasUsage = Boolean(state.usage_quantity.trim());
      if (isExact && hasUsage) {
        const remainingCheck = calculateRemaining(
          line.available_quantity,
          line.available_unit,
          state.usage_quantity,
          state.usage_unit,
        );
        const clampedToZero = Boolean(
          remainingCheck?.shortfall && line.available_quantity && line.available_unit,
        );
        linesPayload.push({
          pantry_item_id: id,
          usage_quantity: clampedToZero ? line.available_quantity! : state.usage_quantity.trim(),
          usage_unit: clampedToZero ? line.available_unit! : state.usage_unit || null,
          expected_quantity: state.expected_quantity,
          approximate_status: "unchanged",
        });
      } else if (state.approximate_status !== "unchanged") {
        linesPayload.push({
          pantry_item_id: id,
          usage_quantity: null,
          usage_unit: null,
          expected_quantity: isExact ? state.expected_quantity : null,
          approximate_status: state.approximate_status,
        });
      }
    }

    if (linesPayload.length === 0) {
      onClose();
      return;
    }

    submitLockRef.current = true;
    setSaving(true);
    setError("");
    try {
      const res = await cookConfirm(cookEventId, linesPayload);
      const resolvedEventId = res.cook_event_id || res.event_id || cookEventId;
      setLastEventId(resolvedEventId);
      setNotice("Pantry updated.");
      toast("Pantry deductions committed.", "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not update the pantry.";
      setError(msg);
      toast(msg, "error");
    } finally {
      setSaving(false);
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
      setNotice("Undo complete — previous pantry quantities restored.");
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
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 sm:items-center sm:p-6">
      <div
        role="dialog"
        aria-labelledby="finish-title"
        className="max-h-[88dvh] w-full max-w-lg overflow-y-auto rounded-t-3xl bg-paper px-4 pb-0 pt-4 sm:rounded-3xl"
      >
        <h2 id="finish-title" className="font-serif text-3xl">
          Update ingredients used?
        </h2>
        <p className="mt-1 text-sm text-muted">
          Review current → projected stock before committing your cook deductions.
        </p>

        {error ? (
          <p role="alert" className="mt-3 rounded-2xl bg-[#fef2f2] px-3 py-2 text-sm text-[#9a3412]">
            {error}
          </p>
        ) : null}

        {notice ? (
          <div className="mt-3 flex items-center justify-between gap-2 rounded-2xl bg-[#e6f4ea] px-4 py-3 text-sm text-[#137333]">
            <span className="font-semibold">{notice}</span>
            {lastEventId ? (
              <button
                type="button"
                onClick={handleUndo}
                disabled={undoing}
                className="shrink-0 rounded-xl bg-white/80 px-3 py-1 font-semibold text-[#137333] ring-1 ring-[#137333]/20 disabled:opacity-50"
              >
                {undoing ? "Undoing…" : "Undo"}
              </button>
            ) : null}
          </div>
        ) : null}

        {plan === null && !error ? <p className="mt-4 text-muted">Preparing deduction preview…</p> : null}
        {plan && matchedLines.length === 0 ? (
          <p className="mt-4 text-muted">None of these ingredients are in the pantry yet.</p>
        ) : null}

        {!notice ? (
          <ul className="mt-4 space-y-3">
            {matchedLines.map((line) => {
              const id = line.pantry_item_id!;
              const state = choices[id];
              if (!state) return null;
              const isExact = line.tracking_mode === "exact";
              const remaining =
                isExact && state.usage_quantity.trim()
                  ? calculateRemaining(
                      line.available_quantity,
                      line.available_unit,
                      state.usage_quantity,
                      state.usage_unit,
                    )
                  : null;
              const currentText =
                line.current_stock ||
                (line.available_quantity
                  ? `${line.available_quantity} ${line.available_unit || ""}`.trim()
                  : "Unknown");
              const projectedText = remaining
                ? remaining.isOut
                  ? `0 ${remaining.unit} · Out`
                  : `${remaining.remaining} ${remaining.unit}`
                : state.approximate_status !== "unchanged"
                  ? state.approximate_status === "out"
                    ? "Used up"
                    : state.approximate_status === "low"
                      ? "Running low"
                      : "Still enough"
                  : line.projected_stock || currentText;

              return (
                <li key={id} className="rounded-2xl bg-card p-3 ring-1 ring-black/5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <p className="font-semibold">{line.ingredient}</p>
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
                    {remaining?.shortfall && remaining.shortfallUnit ? (
                      <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-semibold text-rose-900">
                        Short by {remaining.shortfall} {remaining.shortfallUnit} — stock will drop to 0
                      </span>
                    ) : null}
                  </div>

                  <p className="mt-0.5 text-sm text-muted">
                    Stock: <strong className="text-ink">{currentText}</strong> →{" "}
                    <strong className="text-herb">{projectedText}</strong>
                  </p>

                  {isExact ? (
                    <div className="mt-2 flex items-center gap-2">
                      <span className="text-xs font-medium text-muted">
                        {line.unspecified_quantity ? "Confirm amount used:" : "Used:"}
                      </span>
                      <input
                        type="text"
                        inputMode="decimal"
                        placeholder={line.unit_mismatch || line.unspecified_quantity ? "Optional" : "0"}
                        value={state.usage_quantity}
                        onChange={(e) =>
                          setChoices((cur) => ({
                            ...cur,
                            [id]: {
                              ...cur[id],
                              usage_quantity: e.target.value,
                              approximate_status: "unchanged",
                            },
                          }))
                        }
                        className="h-9 w-24 rounded-xl bg-[#f6f1e8] px-2 text-sm font-medium outline-none ring-1 ring-transparent focus:ring-herb"
                      />
                      <span className="text-xs font-semibold">{state.usage_unit}</span>
                    </div>
                  ) : null}

                  {(!isExact || line.unit_mismatch || line.unspecified_quantity) && !state.usage_quantity.trim() ? (
                    <div className="mt-2 flex flex-wrap gap-2">
                      {(
                        [
                          ["unchanged", "Leave as is"],
                          ["low", "Running low"],
                          ["out", "Used up"],
                        ] as const
                      ).map(([status, label]) => (
                        <button
                          key={status}
                          type="button"
                          aria-pressed={state.approximate_status === status}
                          onClick={() =>
                            setChoices((cur) => ({
                              ...cur,
                              [id]: { ...cur[id], approximate_status: status },
                            }))
                          }
                          className={`h-9 rounded-full px-3 text-xs font-semibold ${
                            state.approximate_status === status ? "bg-herb text-white" : "bg-[#efeae2]"
                          }`}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
        ) : null}

        <div className="sticky bottom-0 -mx-4 mt-4 flex gap-2 border-t border-black/5 bg-paper/95 px-4 pb-[calc(1rem+env(safe-area-inset-bottom))] pt-3 backdrop-blur-md">
          <button
            type="button"
            onClick={onClose}
            className="h-12 flex-1 rounded-2xl bg-card font-semibold ring-1 ring-black/10"
          >
            {notice ? "Done" : "Cancel"}
          </button>
          {!notice ? (
            <button
              type="button"
              onClick={save}
              disabled={saving || matchedLines.length === 0}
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
