"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { confirmGroceries, tonightRecommendations } from "@/lib/api";
import type { Recommendation, TonightBuckets } from "@/lib/adapt";
import type { PantryDraft } from "@/lib/pantry";
import { useUserProfile } from "@/lib/useUserProfile";
import { HomeTabs } from "./HomeTabs";
import { Brand, Shell } from "./Shell";

const EMPTY_BUCKETS: TonightBuckets = {
  ready_to_cook: [],
  works_with_swap: [],
  almost_there: [],
  use_these_first: [],
};

const SECTIONS: { key: keyof TonightBuckets; title: string; subtitle: string }[] = [
  {
    key: "use_these_first",
    title: "Use these first",
    subtitle: "Recipes that use something you flagged to use soon",
  },
  {
    key: "ready_to_cook",
    title: "Ready to cook",
    subtitle: "Core and flexible ingredients are already in the pantry",
  },
  {
    key: "works_with_swap",
    title: "Works with a swap",
    subtitle: "Core ingredients are covered. One or two flexible items can change.",
  },
  {
    key: "almost_there",
    title: "Almost there",
    subtitle: "Only one or two core ingredients are missing",
  },
];

export function TonightScreen() {
  const [tag, setTag] = useState("All");
  const [section, setSection] = useState<"all" | keyof TonightBuckets>("all");
  const [buckets, setBuckets] = useState<TonightBuckets>(EMPTY_BUCKETS);
  const [pantryCount, setPantryCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [addedIds, setAddedIds] = useState<Record<string, boolean>>({});
  const [addingId, setAddingId] = useState("");
  const { customCategories } = useUserProfile();
  const activeTag = tag !== "All" && !customCategories.includes(tag) ? "All" : tag;

  useEffect(() => {
    let cancelled = false;
    tonightRecommendations(activeTag)
      .then((result) => {
        if (cancelled) return;
        setBuckets(result.buckets);
        setPantryCount(result.pantry_count);
        setError("");
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeTag]);

  async function addMissing(recipeId: string, items: string[]) {
    if (items.length === 0 || addingId) return;
    setAddingId(recipeId);
    setError("");
    const drafts: PantryDraft[] = items.map((name) => ({
      name,
      quantity_label: null,
      storage: "pantry",
      brand_variant: null,
      is_staple: false,
      use_soon: false,
      expiry_date: null,
    }));
    try {
      await confirmGroceries("shopping_list", drafts);
      setAddedIds((current) => ({ ...current, [recipeId]: true }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add those items.");
    } finally {
      setAddingId("");
    }
  }

  const visible = section === "all" ? SECTIONS : SECTIONS.filter((item) => item.key === section);
  const total = SECTIONS.reduce((sum, item) => sum + (buckets[item.key]?.length ?? 0), 0);

  return (
    <Shell>
      <Brand />
      <HomeTabs view="tonight" />
      <header className="mb-5">
        <p className="text-sm font-semibold uppercase tracking-wider text-muted">Saved recipes first</p>
        <h1 className="mt-1 font-serif text-4xl tracking-tight">What can I cook tonight?</h1>
        <p className="mt-2 text-muted">{`${pantryCount} pantry ${pantryCount === 1 ? "item" : "items"} matched by role, not by a percentage.`}</p>
      </header>

      <div className="mb-4 flex justify-end">
        <Link href="/add" className="h-11 rounded-2xl bg-herb px-4 text-sm font-semibold leading-[2.75rem] text-white">
          Save a reel
        </Link>
      </div>

      <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none]">
        {["All", ...customCategories].map((item) => (
          <button
            key={item}
            type="button"
            aria-pressed={activeTag === item}
            onClick={() => {
              setLoading(true);
              setTag(item);
            }}
            className={`h-10 shrink-0 rounded-full px-4 text-sm font-semibold ${
              activeTag === item ? "bg-ink text-white" : "bg-card ring-1 ring-black/10"
            }`}
          >
            {item}
          </button>
        ))}
      </div>

      <div className="-mx-4 mt-3 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none]">
        <button
          type="button"
          aria-pressed={section === "all"}
          onClick={() => setSection("all")}
          className={`h-10 shrink-0 rounded-full px-4 text-sm font-semibold ${
            section === "all" ? "bg-herb text-white" : "bg-card ring-1 ring-black/10"
          }`}
        >
          All
        </button>
        {SECTIONS.map((item) => (
          <button
            key={item.key}
            type="button"
            aria-pressed={section === item.key}
            onClick={() => setSection(item.key)}
            className={`h-10 shrink-0 rounded-full px-4 text-sm font-semibold ${
              section === item.key ? "bg-herb text-white" : "bg-card ring-1 ring-black/10"
            }`}
          >
            {item.title} ({buckets[item.key]?.length ?? 0})
          </button>
        ))}
      </div>

      {loading ? <p className="mt-6 text-muted">Checking the pantry against saved recipes…</p> : null}
      {error ? (
        <p role="alert" className="mt-6 text-sm text-[#9a3412]">
          {error}
        </p>
      ) : null}

      {!loading && !error && total === 0 ? (
        <div className="mt-6 rounded-3xl border border-dashed border-[#d9d0c3] px-5 py-10 text-center">
          <p className="font-serif text-3xl">Nothing to cook from yet</p>
          <p className="mt-2 text-muted">Save a recipe, then stock the pantry. Garnish-only gaps still count as ready.</p>
        </div>
      ) : null}

      {!loading && !error ? (
        <div className="mt-6 space-y-8">
          {visible.map((item) => (
            <section key={item.key}>
              <h2 className="font-serif text-3xl">{item.title}</h2>
              <p className="mt-1 text-sm text-muted">{item.subtitle}</p>
              {(buckets[item.key] ?? []).length === 0 ? (
                <p className="mt-3 text-sm text-muted">No saved recipes in this group.</p>
              ) : (
                <div className="mt-3 space-y-3">
                  {(buckets[item.key] ?? []).map((recipe) => (
                    <RecommendationCard
                      key={`${item.key}-${recipe.recipe_id}`}
                      recipe={recipe}
                      added={Boolean(addedIds[recipe.recipe_id])}
                      adding={addingId === recipe.recipe_id}
                      onAddMissing={() => addMissing(recipe.recipe_id, recipe.missing_core)}
                    />
                  ))}
                </div>
              )}
            </section>
          ))}
        </div>
      ) : null}
    </Shell>
  );
}

function RecommendationCard({
  recipe,
  added,
  adding,
  onAddMissing,
}: {
  recipe: Recommendation;
  added: boolean;
  adding: boolean;
  onAddMissing: () => void;
}) {
  return (
    <article className="rounded-3xl bg-card p-4 ring-1 ring-black/5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-xl font-semibold leading-tight">
            <Link href={`/recipes/${recipe.recipe_id}`} className="hover:underline">
              {recipe.title}
            </Link>
          </h3>
          <p className="mt-1 text-sm text-muted">
            {recipe.creator_handle ? `@${recipe.creator_handle.replace(/^@/, "")}` : "Saved recipe"}
            {recipe.prep_time_minutes ? ` · ${recipe.prep_time_minutes} min` : ""}
            {recipe.servings ? ` · ${recipe.servings} servings` : ""}
          </p>
        </div>
        {recipe.is_use_soon_priority ? (
          <span className="shrink-0 rounded-full bg-banner px-2.5 py-1 text-xs font-semibold text-banner-ink">
            Use soon
          </span>
        ) : null}
      </div>
      <dl className="mt-3 space-y-1.5 rounded-2xl bg-paper p-3 text-sm">
        <div>
          <dt className="inline font-semibold">Why it works: </dt>
          <dd className="inline text-muted">{recipe.why_it_works}</dd>
        </div>
        <div>
          <dt className="inline font-semibold">What changes: </dt>
          <dd className="inline text-muted">{recipe.what_changes}</dd>
        </div>
        <div>
          <dt className="inline font-semibold">Result: </dt>
          <dd className="inline text-muted">{recipe.result_difference}</dd>
        </div>
      </dl>
      <div className="mt-3 flex flex-wrap items-center justify-end gap-2">
        {recipe.missing_core.length > 0 ? (
          <button
            type="button"
            onClick={onAddMissing}
            disabled={added || adding}
            className="h-10 rounded-2xl bg-paper px-3 text-sm font-semibold ring-1 ring-black/10 disabled:text-herb"
          >
            {added ? "Added to list" : adding ? "Adding…" : `Add ${recipe.missing_core.length} missing`}
          </button>
        ) : null}
        <Link href={`/recipes/${recipe.recipe_id}`} className="h-10 rounded-2xl bg-paper px-3 text-sm font-semibold leading-10 ring-1 ring-black/10">
          View card
        </Link>
        <Link href={`/recipes/${recipe.recipe_id}?adapt=1`} className="h-10 rounded-2xl bg-herb px-3 text-sm font-semibold leading-10 text-white">
          Adapt
        </Link>
      </div>
    </article>
  );
}
