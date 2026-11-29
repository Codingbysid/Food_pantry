"use client";

import { useState } from "react";
import { applyDiffEdits, syncAdaptedIngredients, syncAdaptedSteps, type AdaptationDiff } from "@/lib/adapt";
import { formatRecipeTime } from "@/lib/time";

const FOLLOW_UPS = ["Make it less spicy", "I only have 20 minutes", "Make it higher protein"];

type Props = {
  diff: AdaptationDiff;
  onSaveAdaptation: (updatedDiff: AdaptationDiff) => void;
  onAddMissingToShopping: (items: string[]) => void;
  onQuickFollowUp: (prompt: string) => void;
  isSaving?: boolean;
};

export function RecipeDiffView({
  diff,
  onSaveAdaptation,
  onAddMissingToShopping,
  onQuickFollowUp,
  isSaving = false,
}: Props) {
  const [draft, setDraft] = useState<AdaptationDiff>(diff);
  const [hasEdits, setHasEdits] = useState(false);

  function updateTitle(value: string) {
    setHasEdits(true);
    setDraft((prev) => ({ ...prev, adapted_title: value }));
  }

  function updateIngredientField(index: number, field: "replacement" | "quantity", value: string) {
    setHasEdits(true);
    setDraft((prev) => {
      const ingredientChanges = prev.ingredient_changes.map((item, itemIndex) =>
        itemIndex === index
          ? { ...item, [field]: value.trim() === "" && field === "quantity" ? null : value }
          : item,
      );
      return {
        ...prev,
        ingredient_changes: ingredientChanges,
        adapted_ingredients: syncAdaptedIngredients(diff.adapted_ingredients ?? [], ingredientChanges),
      };
    });
  }

  function updateStepInstruction(index: number, value: string) {
    setHasEdits(true);
    setDraft((prev) => {
      const stepChanges = prev.step_changes.map((step, stepIndex) =>
        stepIndex === index ? { ...step, updated_instruction: value } : step,
      );
      return {
        ...prev,
        step_changes: stepChanges,
        adapted_steps: syncAdaptedSteps(diff.adapted_steps ?? [], stepChanges),
      };
    });
  }

  return (
    <div className="space-y-4 rounded-3xl bg-card p-4 ring-1 ring-black/5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold uppercase tracking-wider text-herb">Adapted version</span>
            {hasEdits ? (
              <span className="rounded-full bg-banner px-2 py-0.5 text-[11px] font-semibold text-banner-ink">
                Edited
              </span>
            ) : null}
          </div>
          <input
            type="text"
            value={draft.adapted_title}
            onChange={(event) => updateTitle(event.target.value)}
            aria-label="Adapted recipe title"
            className="mt-1 w-full rounded-xl border border-transparent bg-transparent px-1 py-0.5 font-serif text-3xl text-ink focus:border-line focus:bg-paper focus:outline-none"
          />
          <div className="mt-1 flex flex-wrap gap-3 px-1 text-sm text-muted">
            {draft.servings ? <span>{draft.servings} servings</span> : null}
            {formatRecipeTime(draft) ? <span>{formatRecipeTime(draft)}</span> : null}
          </div>
        </div>
        <div className="flex items-center gap-2">
          {hasEdits ? (
            <button
              type="button"
              onClick={() => {
                setDraft(diff);
                setHasEdits(false);
              }}
              className="h-11 rounded-2xl bg-paper px-3 text-sm font-semibold ring-1 ring-black/10"
            >
              Reset
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => onSaveAdaptation(applyDiffEdits(draft))}
            disabled={isSaving}
            className="h-11 shrink-0 rounded-2xl bg-herb px-4 text-sm font-semibold text-white disabled:opacity-50"
          >
            {isSaving ? "Saving…" : "Save version"}
          </button>
        </div>
      </div>

      {draft.allergy_warnings.length > 0 ? (
        <div className="rounded-2xl bg-[#fde8e2] p-3 text-sm text-[#9a3412]">
          <p className="font-semibold">Check the label</p>
          <ul className="mt-1 list-disc pl-4 text-xs">
            {draft.allergy_warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {draft.clarifying_question ? (
        <div className="rounded-2xl bg-banner p-3 text-sm text-banner-ink">
          <p className="font-semibold">Quick check before you cook</p>
          <p className="mt-1">{draft.clarifying_question}</p>
        </div>
      ) : null}

      {draft.ingredient_changes.length > 0 ? (
        <div className="space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-muted">Ingredient changes</h4>
          <div className="divide-y divide-line rounded-2xl ring-1 ring-black/5">
            {draft.ingredient_changes.map((change, index) => (
              <div key={`${change.original}-${index}`} className="space-y-2 p-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-full bg-[#fde8e2] px-2 py-0.5 text-[#9a3412] line-through">
                    {change.original}
                  </span>
                  <span className="text-muted">→</span>
                  {change.action === "omit" ? (
                    <span className="rounded-full bg-[#efeae2] px-2 py-0.5 font-semibold">Omit</span>
                  ) : (
                    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
                      <input
                        type="text"
                        value={change.quantity ?? ""}
                        onChange={(event) => updateIngredientField(index, "quantity", event.target.value)}
                        placeholder="Qty"
                        aria-label={`Quantity for ${change.replacement ?? change.original}`}
                        className="h-9 w-24 rounded-xl bg-[#e7f3ef] px-2 text-sm font-semibold text-herb"
                      />
                      <input
                        type="text"
                        value={change.replacement ?? ""}
                        onChange={(event) => updateIngredientField(index, "replacement", event.target.value)}
                        placeholder="Replacement"
                        aria-label={`Replacement for ${change.original}`}
                        className="h-9 min-w-32 flex-1 rounded-xl bg-[#e7f3ef] px-2 text-sm font-semibold text-herb"
                      />
                    </div>
                  )}
                </div>
                <p className="text-sm text-muted">{change.role_reasoning}</p>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {draft.step_changes.length > 0 ? (
        <div className="space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-muted">Step adjustments</h4>
          {draft.step_changes.map((step, index) => (
            <div key={`${step.step_number}-${index}`} className="rounded-2xl bg-paper p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold">Step {step.step_number}</span>
                {step.timing_delta ? (
                  <span className="rounded-full bg-[#e7eef8] px-2 py-0.5 text-xs font-semibold text-[#1e4d8c]">
                    {step.timing_delta}
                  </span>
                ) : null}
              </div>
              <p className="mt-1 text-sm text-[#9a3412] line-through">{step.original_instruction}</p>
              <textarea
                rows={2}
                value={step.updated_instruction}
                onChange={(event) => updateStepInstruction(index, event.target.value)}
                aria-label={`Updated instruction for step ${step.step_number}`}
                className="mt-2 w-full rounded-xl bg-card px-3 py-2 text-sm ring-1 ring-black/5"
              />
              <p className="mt-1 text-sm text-muted">{step.reason}</p>
            </div>
          ))}
        </div>
      ) : null}

      <p className="rounded-2xl bg-paper p-3 text-sm">
        <span className="font-semibold">Expected difference: </span>
        {draft.impact_summary}
      </p>

      {draft.missing_for_shopping_list.length > 0 ? (
        <button
          type="button"
          onClick={() => onAddMissingToShopping(draft.missing_for_shopping_list)}
          className="h-11 w-full rounded-2xl bg-paper text-sm font-semibold ring-1 ring-black/10"
        >
          Add {draft.missing_for_shopping_list.length} missing item
          {draft.missing_for_shopping_list.length === 1 ? "" : "s"} to shopping list
        </button>
      ) : null}

      <div className="flex flex-wrap gap-2">
        {FOLLOW_UPS.map((chip) => (
          <button
            key={chip}
            type="button"
            onClick={() => onQuickFollowUp(chip)}
            className="h-9 rounded-full bg-paper px-3 text-sm font-semibold ring-1 ring-black/10"
          >
            {chip}
          </button>
        ))}
      </div>
    </div>
  );
}
