"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { confirmGroceries, tonightRecommendations } from "@/lib/api";
import type { Recommendation, TonightBuckets } from "@/lib/adapt";
import { isNonPurchasableItem, type PantryDraft } from "@/lib/pantry";
import { formatRecipeTime } from "@/lib/time";
import { isSupabaseConfigured, supabase } from "@/lib/supabase";
import { useUserProfile } from "@/lib/useUserProfile";
import { HomeTabs } from "./HomeTabs";
import { SkeletonCard } from "./SkeletonCard";
import { Brand, Shell } from "./Shell";

const EMPTY_BUCKETS: TonightBuckets = {
  ready_to_cook: [],
  check_quantities: [],
  works_with_swap: [],
  almost_there: [],
  needs_adaptation: [],
  unresolved: [],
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
    key: "check_quantities",
    title: "Check quantities",
    subtitle: "The names match, but a required amount still needs checking.",
  },
  {
    key: "works_with_swap",
    title: "Works with a swap",
    subtitle: "A specific pantry item can stand in.",
  },
  {
    key: "almost_there",
    title: "Almost there",
    subtitle: "One or two required items are still missing.",
  },
  {
    key: "needs_adaptation",
    title: "Needs adaptation",
    subtitle: "A swap is not available, or a diet or label question is unresolved.",
  },
  {
    key: "unresolved",
    title: "Finish the card",
    subtitle: "These saved cards are missing ingredients or steps.",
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
  const [firstName, setFirstName] = useState<string | null>(null);
  const { customCategories } = useUserProfile();
  const activeTag = tag !== "All" && !customCategories.includes(tag) ? "All" : tag;

  useEffect(() => {
    if (!isSupabaseConfigured) return;
    let cancelled = false;
    supabase.auth
      .getSession()
      .then(({ data }) => {
        if (cancelled) return;
        const rawName = data.session?.user?.user_metadata?.full_name;
        if (typeof rawName === "string" && rawName.trim()) {
          setFirstName(rawName.trim().split(/\s+/)[0]);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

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
    const purchasable = items.filter((name) => !isNonPurchasableItem(name));
    if (purchasable.length === 0 || addingId) return;
    setAddingId(recipeId);
    setError("");
    const drafts: PantryDraft[] = purchasable.map((name) => ({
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
        {firstName ? <p className="mb-0.5 text-sm font-semibold text-herb">Hi, {firstName}</p> : null}
        <p className="text-sm font-semibold uppercase tracking-wider text-muted">Saved recipes first</p>
        <h1 className="mt-1 font-serif text-4xl tracking-tight">What can I cook tonight?</h1>
        <p className="mt-2 text-muted">{`${pantryCount} pantry ${pantryCount === 1 ? "item" : "items"} on hand.`}</p>
      </header>

      <div className="mb-4 flex justify-end">
        <Link href="/add" className="h-11 rounded-2xl bg-herb px-4 text-sm font-semibold leading-[2.75rem] text-white">
          Save a reel
        </Link>
      </div>

      <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 no-scrollbar">
        {["All", ...customCategories].map((item) => (
          <button
            key={item}
            type="button"
            aria-pressed={activeTag === item}
            onClick={() => {
              if (item === activeTag) return;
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

      <div className="-mx-4 mt-3 flex gap-2 overflow-x-auto px-4 pb-1 no-scrollbar">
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

      {loading ? <SkeletonCard count={4} /> : null}
      {error ? (
        <p role="alert" className="mt-6 text-sm text-[#9a3412]">
          {error}
        </p>
      ) : null}

      {!loading && !error && total === 0 ? (
        <div className="kitchen-card mt-6 rounded-3xl px-5 py-10 text-center">
          <p className="text-base text-muted">Save a reel to see what you can cook tonight.</p>
          <Link href="/add" className="mt-4 inline-flex min-h-10 items-center rounded-2xl bg-stone-900 px-4 text-sm font-semibold text-white">
            Save your first Instagram Reel
          </Link>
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
                      onAddMissing={() => addMissing(recipe.recipe_id, recipe.missing_required ?? [])}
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
  const [detailsOpen, setDetailsOpen] = useState(false);
  const missing = recipe.missing_required ?? [];
  const summary = recipe.swap_plan?.[0] || recipe.what_changes;
  const primary = recipe.bucket === "ready_to_cook" ? "Cook" : recipe.bucket === "unresolved" ? "Finish card" : "Adapt";
  const pills = [
    recipe.bucket === "ready_to_cook" ? { label: "Ready to cook", className: "bg-emerald-100 text-emerald-900" } : null,
    recipe.bucket === "works_with_swap" ? { label: "Works with a swap", className: "bg-amber-100 text-amber-950" } : null,
    recipe.is_use_soon_priority ? { label: "Use these first", className: "bg-amber-100 text-amber-950" } : null,
    recipe.bucket === "almost_there" ? { label: "Almost there", className: "bg-stone-100 text-stone-900" } : null,
  ].filter((item): item is { label: string; className: string } => Boolean(item));

  return (
    <article className="kitchen-card rounded-3xl p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          {pills.length > 0 ? (
            <div className="flex flex-wrap gap-2">
              {pills.map((pill) => (
                <span key={pill.label} className={`inline-flex min-h-10 items-center rounded-full px-3 text-xs font-semibold ${pill.className}`}>
                  {pill.label}
                </span>
              ))}
            </div>
          ) : null}
          <h3 className="mt-2 text-xl font-semibold leading-tight text-stone-900">{recipe.title}</h3>
          <p className="mt-1 text-sm text-muted">
            {formatRecipeTime(recipe) || "Time not listed"}
            {recipe.is_use_soon_priority ? " · Use soon" : ""}
          </p>
          <p className="mt-2 text-sm">{summary}</p>
        </div>
      </div>
      {detailsOpen ? (
        <dl className="mt-3 space-y-1.5 rounded-2xl bg-paper p-3 text-sm">
          <div>
            <dt className="font-semibold">Why this works</dt>
            <dd className="text-muted">{recipe.why_it_works}</dd>
          </div>
          <div>
            <dt className="font-semibold">What changes</dt>
            <dd className="text-muted">{recipe.what_changes}</dd>
          </div>
          {(recipe.dietary_conflicts ?? []).length > 0 ? (
            <div>
              <dt className="font-semibold">Kitchen conflict</dt>
              <dd className="text-muted">{recipe.dietary_conflicts.join("; ")}</dd>
            </div>
          ) : null}
        </dl>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center justify-end gap-2">
        <button type="button" onClick={() => setDetailsOpen((open) => !open)} className="min-h-10 rounded-2xl px-3 text-sm font-semibold text-muted">
          {detailsOpen ? "Hide why" : "Why this works"}
        </button>
        {missing.length > 0 ? (
          <button
            type="button"
            onClick={onAddMissing}
            disabled={added || adding}
            className="min-h-10 rounded-2xl bg-[#FAF9F6] px-3 text-sm font-semibold ring-1 ring-black/10 disabled:text-herb"
          >
            {added ? "Added to list" : adding ? "Adding…" : `Add ${missing.length} missing`}
          </button>
        ) : null}
        <Link
          href={recipe.bucket === "ready_to_cook" ? `/recipes/${recipe.recipe_id}` : `/recipes/${recipe.recipe_id}?adapt=1`}
          className="inline-flex min-h-10 items-center rounded-2xl bg-herb px-3 text-sm font-semibold text-white"
        >
          {primary}
        </Link>
      </div>
    </article>
  );
}
