"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { saveRecipe, updateRecipe } from "@/lib/api";
import { useToast } from "./ToastProvider";
import { useUserProfile } from "@/lib/useUserProfile";
import { ROLE_META, ROLES } from "@/lib/roles";
import type { ExtractedRecipe, Ingredient, IngredientRole, RecipeDraft, RecipeSourceType, RecipeStep, SavedRecipe } from "@/lib/types";

const fieldClass =
  "w-full rounded-2xl bg-[#f6f1e8] px-3 py-2.5 text-base text-ink outline-none ring-1 ring-transparent focus:ring-herb";

function blankToNull(value: string) {
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
}

function parseOptionalInt(value: string) {
  if (!value.trim()) return null;
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed < 0) return null;
  return Math.round(parsed);
}

function renumber(steps: RecipeStep[]) {
  return steps.map((step, index) => ({ ...step, step_number: index + 1 }));
}

export function EditableRecipeCard({
  initial,
  sourceUrl,
  rawCaption,
  sourceType,
  recipeId,
  onCancel,
  onSaved,
  onDelete,
}: {
  initial: ExtractedRecipe;
  sourceUrl: string | null;
  rawCaption: string | null;
  sourceType?: RecipeSourceType | null;
  recipeId?: string;
  onCancel?: () => void;
  onSaved?: (saved: SavedRecipe) => void;
  onDelete?: () => void;
}) {
  const router = useRouter();
  const { toast } = useToast();
  const { customCategories } = useUserProfile();
  const [recipe, setRecipe] = useState<ExtractedRecipe>(initial);
  const [source, setSource] = useState(sourceUrl ?? "");
  const [tagDraft, setTagDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const tagOptions = Array.from(new Set([...customCategories, ...recipe.tags]));

  function patch(partial: Partial<ExtractedRecipe>) {
    setRecipe((current) => ({ ...current, ...partial }));
  }

  function dismissGap(index: number) {
    setRecipe((current) => {
      const missing_fields = current.missing_fields.filter((_, itemIndex) => itemIndex !== index);
      return {
        ...current,
        missing_fields,
        extraction_status: missing_fields.length > 0 ? "needs_review" : "complete",
      };
    });
  }

  function updateIngredient(index: number, partial: Partial<Ingredient>) {
    setRecipe((current) => ({
      ...current,
      ingredients: current.ingredients.map((item, itemIndex) =>
        itemIndex === index ? { ...item, ...partial } : item,
      ),
    }));
  }

  function updateStep(index: number, partial: Partial<RecipeStep>) {
    setRecipe((current) => ({
      ...current,
      steps: current.steps.map((step, stepIndex) => (stepIndex === index ? { ...step, ...partial } : step)),
    }));
  }

  function toggleTag(tag: string) {
    setRecipe((current) => {
      const has = current.tags.includes(tag);
      return {
        ...current,
        tags: has ? current.tags.filter((item) => item !== tag) : [...current.tags, tag],
      };
    });
  }

  function addTag() {
    const next = tagDraft.trim();
    if (!next || recipe.tags.includes(next)) {
      setTagDraft("");
      return;
    }
    patch({ tags: [...recipe.tags, next] });
    setTagDraft("");
  }

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!recipe.title.trim()) {
      setError("Add a title before saving.");
      return;
    }
    const unnamed = recipe.ingredients.some((item) => !item.name.trim());
    if (unnamed) {
      setError("Name each ingredient, or remove the blank row.");
      return;
    }
    const blankStep = recipe.steps.some((step) => !step.instruction.trim());
    if (blankStep) {
      setError("Write each step, or remove the blank one.");
      return;
    }

    const cleanedSourceUrl = blankToNull(source);
    const resolvedSourceType =
      sourceType ??
      recipe.source_type ??
      (cleanedSourceUrl && /instagram\.com|instagr\.am/i.test(cleanedSourceUrl) ? "instagram" : null);

    const draft: RecipeDraft = {
      ...recipe,
      title: recipe.title.trim(),
      creator_handle: blankToNull(recipe.creator_handle ?? ""),
      source_url: cleanedSourceUrl,
      raw_caption: rawCaption,
      source_type: resolvedSourceType,
      ingredients: recipe.ingredients.map((item) => ({
        ...item,
        name: item.name.trim(),
        quantity: blankToNull(item.quantity ?? ""),
        unit: blankToNull(item.unit ?? ""),
      })),
      steps: renumber(
        recipe.steps.map((step) => ({
          ...step,
          instruction: step.instruction.trim(),
        })),
      ),
      missing_fields: recipe.missing_fields.map((item) => item.trim()).filter(Boolean),
      extraction_status: recipe.missing_fields.some((item) => item.trim()) ? "needs_review" : "complete",
    };

    setSaving(true);
    setError("");
    try {
      if (recipeId) {
        const updated = await updateRecipe(recipeId, draft);
        toast("Recipe saved.", "success");
        if (onSaved) {
          onSaved(updated);
        } else {
          router.push("/");
        }
      } else {
        await saveRecipe(draft);
        toast("Recipe saved.", "success");
        router.push("/");
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not save this recipe.";
      setError(message);
      toast(message, "error");
      setSaving(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-5">
      {recipe.extraction_status === "needs_review" ? (
        <div className="rounded-3xl bg-banner px-4 py-4 text-banner-ink ring-1 ring-[#e4c56a]">
          <p className="font-semibold">
            {recipe.missing_fields.every((field) => field.toLowerCase().startsWith("estimated"))
              ? "A few amounts were filled in"
              : "This card is missing a few details"}
          </p>
          <p className="mt-1 text-sm">
            {recipe.missing_fields.every((field) => field.toLowerCase().startsWith("estimated"))
              ? "The Reel did not state these, so they are kitchen estimates already written into the card."
              : "Fill them in below, then mark each note done. Stated amounts were not guessed."}
          </p>
          {recipe.missing_fields.length > 0 ? (
            <ul className="mt-3 space-y-2">
              {recipe.missing_fields.map((field, index) => (
                <li key={`${field}-${index}`} className="flex items-center justify-between gap-3">
                  <span>{field}</span>
                  <button
                    type="button"
                    onClick={() => dismissGap(index)}
                    className="h-9 shrink-0 rounded-full bg-white/80 px-3 text-sm font-semibold"
                  >
                    {field.toLowerCase().startsWith("estimated") ? "OK" : "Done"}
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      <section className="rounded-3xl bg-card p-4 ring-1 ring-black/5">
        <label htmlFor="title" className="text-sm font-semibold text-muted">
          Title
        </label>
        <input
          id="title"
          value={recipe.title}
          onChange={(event) => patch({ title: event.target.value })}
          className="mt-1 w-full bg-transparent font-serif text-4xl leading-tight outline-none"
        />
        <div className="mt-4 grid gap-3">
          <label className="block">
            <span className="text-sm font-semibold text-muted">Creator</span>
            <input
              value={recipe.creator_handle ?? ""}
              onChange={(event) => patch({ creator_handle: event.target.value || null })}
              placeholder="@handle"
              className={`${fieldClass} mt-1`}
            />
          </label>
          <label className="block">
            <span className="text-sm font-semibold text-muted">Source link</span>
            <input
              value={source}
              onChange={(event) => setSource(event.target.value)}
              inputMode="url"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              placeholder="https://www.instagram.com/reel/…"
              className={`${fieldClass} mt-1`}
            />
          </label>
          <div className="grid grid-cols-3 gap-3">
            <label className="block">
              <span className="text-sm font-semibold text-muted">Prep (min)</span>
              <input
                inputMode="numeric"
                value={recipe.prep_time_minutes ?? ""}
                onChange={(event) => patch({ prep_time_minutes: parseOptionalInt(event.target.value) })}
                className={`${fieldClass} mt-1`}
              />
            </label>
            <label className="block">
              <span className="text-sm font-semibold text-muted">Cook (min)</span>
              <input
                inputMode="numeric"
                value={recipe.cook_time_minutes ?? ""}
                onChange={(event) => patch({ cook_time_minutes: parseOptionalInt(event.target.value) })}
                className={`${fieldClass} mt-1`}
              />
            </label>
            <label className="block">
              <span className="text-sm font-semibold text-muted">Servings</span>
              <input
                inputMode="numeric"
                value={recipe.servings ?? ""}
                onChange={(event) => patch({ servings: parseOptionalInt(event.target.value) })}
                className={`${fieldClass} mt-1`}
              />
            </label>
          </div>
        </div>
      </section>

      <section>
        <h2 className="font-serif text-2xl">Tags</h2>
        <div className="mt-2 flex flex-wrap gap-2">
          {tagOptions.map((tag) => {
            const on = recipe.tags.includes(tag);
            return (
              <button
                key={tag}
                type="button"
                aria-pressed={on}
                onClick={() => toggleTag(tag)}
                className={`h-10 rounded-full px-3 text-sm font-semibold ${
                  on ? "bg-herb text-white" : "bg-card text-ink ring-1 ring-black/10"
                }`}
              >
                {tag}
              </button>
            );
          })}
        </div>
        <div className="mt-3 flex gap-2">
          <input
            value={tagDraft}
            onChange={(event) => setTagDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                addTag();
              }
            }}
            placeholder="Add a tag"
            aria-label="Add a tag"
            className={fieldClass}
          />
          <button type="button" onClick={addTag} className="h-12 shrink-0 rounded-2xl bg-card px-4 font-semibold ring-1 ring-black/10">
            Add
          </button>
        </div>
      </section>

      <section>
        <div>
          <h2 className="font-serif text-2xl">Ingredients</h2>
          <p className="mt-1 text-sm text-muted">Core stays. Flexible can swap. Garnish is optional.</p>
        </div>
        <ul className="mt-3 space-y-3">
          {recipe.ingredients.map((ingredient, index) => (
            <li key={index} className="rounded-3xl bg-card p-3 ring-1 ring-black/5">
              <div className="flex gap-2">
                <input
                  aria-label={`Ingredient ${index + 1} name`}
                  value={ingredient.name}
                  onChange={(event) => updateIngredient(index, { name: event.target.value })}
                  placeholder="Ingredient"
                  className={fieldClass}
                />
                <button
                  type="button"
                  aria-label={`Remove ${ingredient.name || "ingredient"}`}
                  onClick={() =>
                    patch({ ingredients: recipe.ingredients.filter((_, itemIndex) => itemIndex !== index) })
                  }
                  className="h-12 shrink-0 rounded-2xl px-3 text-sm font-semibold text-[#9a3412]"
                >
                  Remove
                </button>
              </div>
              <div className="mt-2 grid grid-cols-2 gap-2">
                <input
                  aria-label={`Quantity for ${ingredient.name || "ingredient"}`}
                  value={ingredient.quantity ?? ""}
                  onChange={(event) => updateIngredient(index, { quantity: event.target.value || null })}
                  placeholder="Quantity"
                  className={`w-full rounded-2xl bg-[#f6f1e8] px-3 py-2.5 text-base text-ink outline-none ring-1 focus:ring-herb ${
                    ingredient.quantity?.trim() ? "ring-transparent" : "ring-[#e4c56a]"
                  }`}
                />
                <input
                  aria-label={`Unit for ${ingredient.name || "ingredient"}`}
                  value={ingredient.unit ?? ""}
                  onChange={(event) => updateIngredient(index, { unit: event.target.value || null })}
                  placeholder="Unit"
                  className={fieldClass}
                />
              </div>
              <div role="radiogroup" aria-label={`Role for ${ingredient.name || "ingredient"}`} className="mt-2 flex rounded-full bg-[#efeae2] p-1">
                {ROLES.map((role) => (
                  <button
                    key={role}
                    type="button"
                    role="radio"
                    aria-checked={ingredient.role === role}
                    onClick={() => updateIngredient(index, { role: role as IngredientRole })}
                    className={`h-9 flex-1 rounded-full text-sm font-semibold ${
                      ingredient.role === role ? ROLE_META[role].selected : "text-[#5c564c]"
                    }`}
                  >
                    {ROLE_META[role].label}
                  </button>
                ))}
              </div>
            </li>
          ))}
        </ul>
        <button
          type="button"
          onClick={() =>
            patch({
              ingredients: [...recipe.ingredients, { name: "", quantity: null, unit: null, role: "flexible" }],
            })
          }
          className="mt-3 h-11 w-full rounded-2xl border border-dashed border-[#d9d0c3] text-sm font-semibold"
        >
          Add ingredient
        </button>
      </section>

      <section>
        <h2 className="font-serif text-2xl">Steps</h2>
        <ol className="mt-3 space-y-3">
          {recipe.steps.map((step, index) => (
            <li key={index} className="rounded-3xl bg-card p-3 ring-1 ring-black/5">
              <div className="flex items-center justify-between">
                <span className="font-serif text-2xl text-herb">{index + 1}</span>
                <button
                  type="button"
                  onClick={() => patch({ steps: renumber(recipe.steps.filter((_, stepIndex) => stepIndex !== index)) })}
                  className="h-9 rounded-full px-3 text-sm font-semibold text-[#9a3412]"
                >
                  Remove
                </button>
              </div>
              <label className="mt-2 block">
                <span className="sr-only">Step {index + 1}</span>
                <textarea
                  value={step.instruction}
                  onChange={(event) => updateStep(index, { instruction: event.target.value })}
                  rows={3}
                  className={fieldClass}
                />
              </label>
              <label className="mt-2 block">
                <span className="text-sm font-semibold text-muted">Minutes, if the step gives one</span>
                <input
                  inputMode="numeric"
                  value={step.timing_minutes ?? ""}
                  onChange={(event) => updateStep(index, { timing_minutes: parseOptionalInt(event.target.value) })}
                  className={`${fieldClass} mt-1`}
                />
              </label>
            </li>
          ))}
        </ol>
        <button
          type="button"
          onClick={() =>
            patch({
              steps: [...recipe.steps, { step_number: recipe.steps.length + 1, instruction: "", timing_minutes: null }],
            })
          }
          className="mt-3 h-11 w-full rounded-2xl border border-dashed border-[#d9d0c3] text-sm font-semibold"
        >
          Add step
        </button>
      </section>

      <div className="sticky bottom-[calc(4.25rem+env(safe-area-inset-bottom))] z-20 -mx-4 border-t border-line bg-paper/95 px-4 pt-3 backdrop-blur-md">
        {error ? (
          <p role="alert" className="mb-2 text-sm text-[#9a3412]">
            {error}
          </p>
        ) : null}
        <div className="flex gap-2">
          {onDelete ? (
            <button
              type="button"
              onClick={() => {
                if (window.confirm(`Delete "${recipe.title}"? This cannot be undone.`)) {
                  onDelete();
                }
              }}
              className="h-12 rounded-2xl bg-card px-4 font-semibold text-[#9a3412] ring-1 ring-black/10 hover:bg-[#fee2e2]"
            >
              Delete
            </button>
          ) : null}
          {onCancel ? (
            <button
              type="button"
              onClick={onCancel}
              className="h-12 rounded-2xl bg-card px-5 font-semibold text-ink ring-1 ring-black/10"
            >
              Cancel
            </button>
          ) : null}
          <button
            type="submit"
            disabled={saving || !recipe.title.trim()}
            className="h-12 flex-1 rounded-2xl bg-herb text-lg font-semibold text-white disabled:opacity-60"
          >
            {saving ? "Saving…" : recipeId ? "Save changes" : "Save Recipe"}
          </button>
        </div>
      </div>
    </form>
  );
}
