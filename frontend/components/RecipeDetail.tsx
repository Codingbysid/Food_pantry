"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { deleteRecipe, getRecipe, listAdaptations } from "@/lib/api";
import type { SavedAdaptation } from "@/lib/adapt";
import type { Ingredient, RecipeStep, SavedRecipe } from "@/lib/types";
import { AdaptDrawer } from "./AdaptDrawer";
import { CookSheet } from "./CookSheet";
import { EditableRecipeCard } from "./EditableRecipeCard";
import { formatRecipeTime } from "@/lib/time";
import { QuantityCheck } from "./QuantityCheck";
import { RecipeReader } from "./RecipeReader";
import { Shell } from "./Shell";

export function RecipeDetail({
  id,
  startAdapt = false,
  initialRequest = "",
}: {
  id: string;
  startAdapt?: boolean;
  initialRequest?: string;
}) {
  const router = useRouter();
  const [recipe, setRecipe] = useState<SavedRecipe | null>(null);
  const [adaptations, setAdaptations] = useState<SavedAdaptation[]>([]);
  const [selected, setSelected] = useState("original");
  const [servings, setServings] = useState<number>(2);
  const [error, setError] = useState("");
  const [adaptOpen, setAdaptOpen] = useState(startAdapt);
  const [cooking, setCooking] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);

  async function handleDelete() {
    if (!recipe) return;
    setDeleting(true);
    try {
      await deleteRecipe(recipe.id);
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete recipe.");
      setDeleting(false);
    }
  }

  useEffect(() => {
    let cancelled = false;
    getRecipe(id)
      .then((row) => {
        if (!cancelled) {
          setRecipe(row);
          if (row.servings) setServings(row.servings);
        }
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      });
    listAdaptations(id)
      .then((rows) => {
        if (!cancelled) setAdaptations(rows);
      })
      .catch(() => {
        if (!cancelled) setAdaptations([]);
      });
    return () => {
      cancelled = true;
    };
  }, [id]);

  const active = adaptations.find((item) => item.id === selected) ?? null;
  const currentIngredients = active?.adapted_ingredients ?? recipe?.ingredients ?? [];

  return (
    <Shell width="narrow">
      <Link href="/?view=library" className="text-sm font-semibold text-herb">
        ← Library
      </Link>
      <div className="mt-4">
        {!recipe && !error ? <p className="text-muted">Loading recipe…</p> : null}
        {error ? (
          <div role="alert" className="rounded-3xl bg-card px-5 py-6 ring-1 ring-black/5">
            <p className="font-serif text-3xl">Recipe unavailable</p>
            <p className="mt-2 text-muted">{error}</p>
          </div>
        ) : null}
        {recipe ? (
          <>
            <div className="mb-4 flex gap-2 overflow-x-auto [scrollbar-width:none]">
              <button
                type="button"
                aria-pressed={selected === "original"}
                onClick={() => setSelected("original")}
                className={`h-10 shrink-0 rounded-full px-4 text-sm font-semibold ${
                  selected === "original" ? "bg-ink text-white" : "bg-card ring-1 ring-black/10"
                }`}
              >
                Original
              </button>
              {adaptations.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  aria-pressed={selected === item.id}
                  onClick={() => setSelected(item.id)}
                  className={`h-10 shrink-0 rounded-full px-4 text-sm font-semibold ${
                    selected === item.id ? "bg-herb text-white" : "bg-card ring-1 ring-black/10"
                  }`}
                >
                  {item.adapted_title}
                </button>
              ))}
            </div>

            {active ? (
              <AdaptedCookView adaptation={active} />
            ) : isEditing ? (
              <EditableRecipeCard
                recipeId={recipe.id}
                initial={recipe}
                sourceUrl={recipe.source_url}
                rawCaption={recipe.raw_caption}
                sourceType={recipe.source_type ?? null}
                onCancel={() => setIsEditing(false)}
                onDelete={handleDelete}
                onSaved={(updated) => {
                  setRecipe(updated);
                  setIsEditing(false);
                }}
              />
            ) : (
              <RecipeReader
                recipe={recipe}
                onEdit={() => setIsEditing(true)}
                onDelete={handleDelete}
                deleting={deleting}
              />
            )}

            {!isEditing ? (
              <div className="pb-24">
                <div className="mt-4">
                  <QuantityCheck
                    recipeId={recipe.id}
                    ingredients={currentIngredients}
                    recipeServings={recipe.servings || 2}
                    chosenServings={servings}
                    onServingsChange={setServings}
                  />
                </div>

                <div className="sticky bottom-[calc(4.25rem+env(safe-area-inset-bottom))] z-40 mt-4 mb-6 flex gap-2 rounded-2xl bg-paper/95 p-2 shadow-sm ring-1 ring-black/5 backdrop-blur-md">
                  <button
                    type="button"
                    onClick={() => setAdaptOpen(true)}
                    className="h-12 flex-1 rounded-2xl bg-herb font-semibold text-white"
                  >
                    Adapt this recipe
                  </button>
                  <button
                    type="button"
                    onClick={() => setCooking(true)}
                    className="h-12 flex-1 rounded-2xl bg-card font-semibold ring-1 ring-black/10"
                  >
                    Cook this dish
                  </button>
                </div>
              </div>
            ) : null}
          </>
        ) : null}
      </div>

      {recipe ? (
        <AdaptDrawer
          recipeId={recipe.id}
          open={adaptOpen}
          initialRequest={initialRequest}
          onClose={() => setAdaptOpen(false)}
          onSaved={(saved) => {
            setAdaptations((current) => [saved, ...current.filter((item) => item.id !== saved.id)]);
            setSelected(saved.id);
          }}
        />
      ) : null}
      {recipe ? (
        <CookSheet
          recipeId={recipe.id}
          recipeTitle={active?.adapted_title || recipe.title}
          ingredients={currentIngredients}
          recipeServings={recipe.servings || 2}
          chosenServings={servings}
          open={cooking}
          onClose={() => setCooking(false)}
        />
      ) : null}
    </Shell>
  );
}

function AdaptedCookView({ adaptation }: { adaptation: SavedAdaptation }) {
  const ingredients = adaptation.adapted_ingredients ?? [];
  const steps = adaptation.adapted_steps ?? [];
  const timeText = formatRecipeTime(adaptation.diff_payload ?? adaptation);
  return (
    <article className="rounded-3xl bg-card p-4 ring-1 ring-black/5">
      <p className="text-xs font-semibold uppercase tracking-wider text-herb">Saved version</p>
      <h1 className="mt-1 font-serif text-4xl tracking-tight">{adaptation.adapted_title}</h1>
      <div className="mt-2 flex flex-wrap gap-3 text-sm text-muted">
        {timeText ? <span>⏱ {timeText}</span> : null}
        {adaptation.servings ? <span>{adaptation.servings} servings</span> : null}
      </div>
      <p className="mt-2 text-sm text-muted">The original card is unchanged.</p>
      <p className="mt-3 text-sm">{adaptation.diff_payload?.impact_summary}</p>
      <h2 className="mt-5 text-sm font-semibold uppercase tracking-wider text-muted">Ingredients</h2>
      <ul className="mt-2 space-y-1">
        {ingredients.map((item: Ingredient) => (
          <li key={`${item.name}-${item.quantity}`}>
            {item.quantity ? `${item.quantity} ` : ""}
            {item.unit ? `${item.unit} ` : ""}
            {item.name}
            {item.note ? <span className="text-sm text-muted"> ({item.note})</span> : null}
          </li>
        ))}
      </ul>
      <h2 className="mt-5 text-sm font-semibold uppercase tracking-wider text-muted">Steps</h2>
      <ol className="mt-2 space-y-3">
        {steps.map((step: RecipeStep) => (
          <li key={step.step_number}>
            <span className="font-semibold">{step.step_number}. </span>
            {step.instruction}
          </li>
        ))}
      </ol>
    </article>
  );
}
