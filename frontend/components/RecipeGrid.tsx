import Link from "next/link";
import { ROLE_META } from "@/lib/roles";
import type { SavedRecipe } from "@/lib/types";
import { SkeletonCard } from "./SkeletonCard";

function metaLine(recipe: SavedRecipe) {
  const count = recipe.ingredients?.length ?? 0;
  const parts = [
    recipe.prep_time_minutes != null ? `${recipe.prep_time_minutes} min` : null,
    recipe.servings != null ? `${recipe.servings} servings` : null,
    `${count} ingredients`,
  ];
  return parts.filter(Boolean).join(" · ");
}

export function RecipeGrid({
  recipes,
  error,
  filtered,
  searching = "",
}: {
  recipes: SavedRecipe[] | null;
  error: string;
  filtered: string | null;
  searching?: string;
}) {
  if (recipes === null && !error) {
    return <SkeletonCard count={4} />;
  }

  if (error) {
    return (
      <div role="alert" className="mt-8 rounded-3xl bg-card px-5 py-6 ring-1 ring-black/5">
        <p className="font-serif text-2xl">Library unavailable</p>
        <p className="mt-2 text-muted">{error}</p>
      </div>
    );
  }

  if (!recipes || recipes.length === 0) {
    return (
      <div className="kitchen-card mt-8 rounded-3xl px-5 py-10 text-center">
        <p className="text-base text-muted">
          {searching
            ? "No recipes match that search."
            : filtered
              ? `Nothing tagged “${filtered}”.`
              : "Your library is waiting for a reel."}
        </p>
        {!searching && !filtered ? (
          <Link href="/add" className="mt-4 inline-flex min-h-10 items-center rounded-2xl bg-stone-900 px-4 text-sm font-semibold text-white">
            Save your first Instagram Reel
          </Link>
        ) : null}
      </div>
    );
  }

  return (
    <ul className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2">
      {recipes.map((recipe) => (
        <li key={recipe.id}>
          <article className="kitchen-card flex h-full flex-col rounded-3xl p-4">
            <div className="flex items-start justify-between gap-3">
              <h2 className="font-serif text-[1.7rem] leading-tight">
                <Link href={`/recipes/${recipe.id}`} className="hover:underline">
                  {recipe.title}
                </Link>
              </h2>
              {recipe.extraction_status === "needs_review" ? (
                <span className="shrink-0 rounded-full bg-banner px-2.5 py-1 text-xs font-semibold text-banner-ink">
                  Needs review
                </span>
              ) : null}
            </div>
            {recipe.creator_handle ? (
              <p className="mt-1 text-sm text-muted">@{recipe.creator_handle.replace(/^@/, "")}</p>
            ) : null}
            <p className="mt-3 text-sm text-muted">{metaLine(recipe)}</p>
            {(recipe.tags?.length ?? 0) > 0 ? (
              <div className="mt-3 flex flex-wrap gap-1.5">
                {(recipe.tags || []).map((tag) => (
                  <span key={tag} className="rounded-full bg-[#efeae2] px-2.5 py-1 text-xs font-semibold">
                    {tag}
                  </span>
                ))}
              </div>
            ) : null}
            {(recipe.ingredients?.length ?? 0) > 0 ? (
              <p className="mt-3 line-clamp-2 text-sm text-[#3f3a34]">
                {(recipe.ingredients || [])
                  .slice(0, 4)
                  .map((item) => {
                    const roleLabel = (ROLE_META[item.role] || ROLE_META.flexible).label.toLowerCase();
                    return `${item.name} (${roleLabel})`;
                  })
                  .join(", ")}
              </p>
            ) : null}
            <div className="mt-4 flex justify-end gap-2">
              <Link href={`/recipes/${recipe.id}`} className="inline-flex min-h-10 items-center rounded-2xl bg-[#FAF9F6] px-3 text-sm font-semibold ring-1 ring-stone-200">
                View card
              </Link>
              <Link href={`/recipes/${recipe.id}?adapt=1`} className="inline-flex min-h-10 items-center rounded-2xl bg-herb px-3 text-sm font-semibold text-white">
                Adapt
              </Link>
            </div>
          </article>
        </li>
      ))}
    </ul>
  );
}
