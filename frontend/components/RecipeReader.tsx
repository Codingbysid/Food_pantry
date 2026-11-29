"use client";

import { useState } from "react";
import { ROLE_META } from "@/lib/roles";
import { formatRecipeTime } from "@/lib/time";
import type { SavedRecipe } from "@/lib/types";

interface RecipeReaderProps {
  recipe: SavedRecipe;
  onEdit: () => void;
  onDelete?: () => void;
  deleting?: boolean;
}

export function RecipeReader({ recipe, onEdit, onDelete, deleting = false }: RecipeReaderProps) {
  const [showCaption, setShowCaption] = useState(false);

  const missingFields = recipe.missing_fields ?? [];
  const tags = recipe.tags ?? [];
  const ingredients = recipe.ingredients ?? [];
  const steps = recipe.steps ?? [];
  const resolvedSourceType =
    recipe.source_type ??
    (recipe.source_url && /instagram\.com|instagr\.am/i.test(recipe.source_url)
      ? "instagram"
      : recipe.raw_caption?.startsWith("AI Suggestion")
        ? "ai_suggestion"
        : "manual");
  const captionSectionLabel =
    resolvedSourceType === "instagram"
      ? "Original reel caption"
      : resolvedSourceType === "ai_suggestion"
        ? "AI Notes"
        : "Recipe Overview";

  return (
    <article className="flex flex-col gap-5">
      {recipe.extraction_status === "needs_review" && missingFields.length > 0 ? (
        <div className="rounded-3xl bg-banner px-4 py-4 text-banner-ink ring-1 ring-[#e4c56a]">
          <p className="font-semibold">
            {missingFields.every((field) => field.toLowerCase().startsWith("estimated"))
              ? "A few amounts were estimated"
              : "This recipe has missing details"}
          </p>
          <p className="mt-1 text-sm">
            {missingFields.every((field) => field.toLowerCase().startsWith("estimated"))
              ? "The creator didn’t state these quantities, so standard kitchen estimates are shown."
              : "Some details could not be extracted from the Reel."}
          </p>
          <ul className="mt-2 list-inside list-disc text-sm space-y-0.5">
            {missingFields.map((field, idx) => (
              <li key={idx}>{field}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {/* Main card */}
      <section className="rounded-3xl bg-card p-5 ring-1 ring-black/5">
        <div className="flex items-start justify-between gap-3">
          <div className="flex-1 min-w-0">
            {tags.length > 0 ? (
              <div className="mb-2 flex flex-wrap gap-1.5">
                {tags.map((tag) => (
                  <span
                    key={tag}
                    className="inline-block rounded-full bg-[#efeae2] px-2.5 py-0.5 text-xs font-semibold text-[#5c564c]"
                  >
                    {tag}
                  </span>
                ))}
              </div>
            ) : null}
            <h1 className="font-serif text-3xl sm:text-4xl text-ink leading-tight">
              {recipe.title}
            </h1>
          </div>
          <div className="shrink-0 flex items-center gap-2">
            <button
              type="button"
              onClick={onEdit}
              className="flex items-center gap-1.5 rounded-full bg-[#f6f1e8] px-3.5 py-2 text-sm font-semibold text-ink ring-1 ring-black/10 hover:bg-[#eae3d5] transition-colors"
              title="Edit recipe details, ingredients, or steps"
            >
              <span>Edit</span>
            </button>
            {onDelete ? (
              <button
                type="button"
                onClick={() => {
                  if (window.confirm(`Delete "${recipe.title}"? This cannot be undone.`)) {
                    onDelete();
                  }
                }}
                disabled={deleting}
                className="flex items-center rounded-full bg-[#f6f1e8] px-3 py-2 text-sm font-semibold text-[#9a3412] ring-1 ring-black/10 hover:bg-[#fee2e2] transition-colors disabled:opacity-50"
                title="Delete this recipe"
              >
                <span>{deleting ? "Deleting…" : "Delete"}</span>
              </button>
            ) : null}
          </div>
        </div>

        {/* Metadata info */}
        <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-muted">
          {resolvedSourceType === "ai_suggestion" ? (
            <span className="inline-flex items-center rounded-full bg-[#e7f3ef] px-2.5 py-0.5 text-xs font-semibold text-herb">
              AI-Generated Recipe
            </span>
          ) : resolvedSourceType === "sample" ? (
            <span className="inline-flex items-center rounded-full bg-[#efeae2] px-2.5 py-0.5 text-xs font-semibold text-ink">
              Sample Recipe
            </span>
          ) : null}
          {recipe.creator_handle ? (
            <span className="font-medium text-ink">by {recipe.creator_handle}</span>
          ) : null}
          {formatRecipeTime(recipe) ? (
            <span className="inline-flex items-center gap-1">
              <span>⏱</span>
              <span>{formatRecipeTime(recipe)}</span>
            </span>
          ) : null}
          {recipe.servings ? (
            <span className="inline-flex items-center gap-1">
              <span>🍽</span>
              <span>{recipe.servings} servings</span>
            </span>
          ) : null}
          {resolvedSourceType === "instagram" && recipe.source_url ? (
            <a
              href={recipe.source_url}
              target="_blank"
              rel="noopener noreferrer"
              className="text-herb hover:underline inline-flex items-center gap-0.5 font-medium"
            >
              <span>Original Reel</span>
              <span aria-hidden="true">↗</span>
            </a>
          ) : null}
        </div>
      </section>

      {/* Ingredients list */}
      <section className="rounded-3xl bg-card p-5 ring-1 ring-black/5">
        <div className="flex items-baseline justify-between mb-3">
          <h2 className="font-serif text-2xl text-ink">Ingredients</h2>
          <span className="text-xs text-muted font-medium">
            {ingredients.length} items
          </span>
        </div>
        <ul className="divide-y divide-black/5">
          {ingredients.map((item, index) => {
            const roleMeta = ROLE_META[item.role] || ROLE_META.flexible;
            return (
              <li
                key={`${item.name}-${index}`}
                className="py-2.5 flex items-center justify-between gap-3 text-base"
              >
                <div className="flex-1 min-w-0">
                  <span className="font-semibold text-ink">
                    {item.quantity ? `${item.quantity} ` : ""}
                    {item.unit ? `${item.unit} ` : ""}
                  </span>
                  <span className="text-ink">{item.name}</span>
                  {item.note ? (
                    <span className="text-sm text-muted"> ({item.note})</span>
                  ) : null}
                </div>
                <span
                  className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold ${roleMeta.quiet}`}
                >
                  {roleMeta.label}
                </span>
              </li>
            );
          })}
        </ul>
      </section>

      {/* Method / Steps */}
      <section className="rounded-3xl bg-card p-5 ring-1 ring-black/5">
        <h2 className="font-serif text-2xl text-ink mb-4">Method</h2>
        <ol className="space-y-4">
          {steps.map((step) => (
            <li key={step.step_number} className="flex gap-3.5 items-start">
              <span className="shrink-0 flex h-7 w-7 items-center justify-center rounded-full bg-herb/10 text-herb font-serif text-base font-bold">
                {step.step_number}
              </span>
              <div className="flex-1 min-w-0 pt-0.5">
                <p className="text-base text-ink leading-relaxed">
                  {step.instruction}
                </p>
                {step.timing_minutes ? (
                  <span className="inline-block mt-1 text-xs font-semibold text-herb bg-herb/10 px-2 py-0.5 rounded-full">
                    {step.timing_minutes} min
                  </span>
                ) : null}
              </div>
            </li>
          ))}
        </ol>
      </section>

      {/* Caption / AI Notes toggle */}
      {recipe.raw_caption ? (
        <section className="rounded-3xl bg-[#f6f1e8] p-4 text-sm text-ink/80">
          <button
            type="button"
            onClick={() => setShowCaption(!showCaption)}
            className="flex items-center justify-between w-full font-semibold text-muted text-xs uppercase tracking-wider"
          >
            <span>{captionSectionLabel}</span>
            <span>{showCaption ? "Hide ▲" : "Show ▼"}</span>
          </button>
          {showCaption ? (
            <p className="mt-3 whitespace-pre-wrap font-sans text-xs text-muted leading-relaxed">
              {recipe.raw_caption}
            </p>
          ) : null}
        </section>
      ) : null}
    </article>
  );
}
