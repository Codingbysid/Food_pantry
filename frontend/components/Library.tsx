"use client";

import { useEffect, useState } from "react";
import { listRecipes } from "@/lib/api";
import { useUserProfile } from "@/lib/useUserProfile";
import type { SavedRecipe } from "@/lib/types";
import { AddRecipeBar } from "./AddRecipeBar";
import { HomeTabs } from "./HomeTabs";
import { Brand, Shell } from "./Shell";
import { FilterPills } from "./FilterPills";
import { RecipeGrid } from "./RecipeGrid";

export function Library() {
  const [tag, setTag] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [recipes, setRecipes] = useState<SavedRecipe[] | null>(null);
  const [error, setError] = useState("");
  const { customCategories } = useUserProfile();
  const activeTag = tag && customCategories.includes(tag) ? tag : null;

  useEffect(() => {
    let cancelled = false;
    listRecipes(activeTag ?? undefined)
      .then((rows) => {
        if (!cancelled) {
          setRecipes(rows);
          setError("");
        }
      })
      .catch((err: Error) => {
        if (!cancelled) {
          setRecipes([]);
          setError(err.message);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [activeTag]);

  const needle = query.trim().toLowerCase();
  const filtered = (recipes ?? []).filter((recipe) => {
    if (!needle) return true;
    const title = recipe.title?.toLowerCase().includes(needle) ?? false;
    const creator = recipe.creator_handle?.toLowerCase().includes(needle) ?? false;
    const ingredient = (recipe.ingredients || []).some((item) =>
      item?.name?.toLowerCase().includes(needle)
    );
    return title || creator || ingredient;
  });

  return (
    <Shell>
      <header className="mb-6">
        <Brand />
        <HomeTabs view="library" />
        <p className="max-w-md text-lg leading-snug text-muted">
          Save a reel, fill in what the caption skipped, and keep a card you can cook from.
        </p>
      </header>
      <AddRecipeBar />
      <FilterPills
        selected={activeTag}
        categories={customCategories}
        onSelect={(next) => {
          setRecipes(null);
          setError("");
          setTag(next);
        }}
      />
      <label className="mt-4 block">
        <span className="sr-only">Search saved recipes</span>
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search by title, creator, or ingredient"
          className="h-12 w-full rounded-2xl bg-card px-4 ring-1 ring-black/10"
        />
      </label>
      <RecipeGrid recipes={recipes === null ? null : filtered} error={error} filtered={activeTag} searching={query.trim()} />
    </Shell>
  );
}
