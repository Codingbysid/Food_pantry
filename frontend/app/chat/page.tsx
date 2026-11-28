"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { listRecipes } from "@/lib/api";
import type { SavedRecipe } from "@/lib/types";
import { Brand } from "@/components/Shell";

export default function ChatPage() {
  const [recipes, setRecipes] = useState<SavedRecipe[] | null>(null);
  const [error, setError] = useState("");
  const router = useRouter();
  const [request, setRequest] = useState("");
  const [recipeId, setRecipeId] = useState("");

  useEffect(() => {
    let cancelled = false;
    listRecipes()
      .then((rows) => {
        if (!cancelled) setRecipes(rows);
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
  }, []);

  return (
    <div className="mx-auto flex h-[calc(100dvh-4rem-env(safe-area-inset-bottom))] w-full max-w-3xl flex-col px-4 pt-6">
      <div className="shrink-0">
        <Brand />
        <header className="mb-5 mt-4">
          <p className="text-sm font-semibold uppercase tracking-wider text-muted">Recipe chat</p>
          <h1 className="mt-1 font-serif text-4xl tracking-tight">Adapt a saved recipe</h1>
        <p className="mt-2 text-muted">Start from a saved recipe. Pantry uses your kitchen settings and what you confirmed you have. It does not invent a new creator recipe.</p>
      </header>
        <form
          className="mb-4 grid gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (!recipeId) {
              setError("Choose a saved recipe to adapt.");
              return;
            }
            const query = new URLSearchParams({ adapt: "1" });
            if (request.trim()) query.set("request", request.trim());
            router.push(`/recipes/${recipeId}?${query.toString()}`);
          }}
        >
          <label className="text-sm font-semibold" htmlFor="cook-request">
            I want to make…
          </label>
          <input
            id="cook-request"
            value={request}
            onChange={(event) => setRequest(event.target.value)}
            placeholder="No cream, use what is in the fridge"
            className="h-12 rounded-2xl bg-card px-3 ring-1 ring-black/10"
          />
          <select
            aria-label="Saved recipe"
            value={recipeId}
            onChange={(event) => setRecipeId(event.target.value)}
            className="h-12 rounded-2xl bg-card px-3 ring-1 ring-black/10"
          >
            <option value="">Choose a saved recipe</option>
            {(recipes ?? []).map((recipe) => (
              <option key={recipe.id} value={recipe.id}>
                {recipe.title}
              </option>
            ))}
          </select>
          <button type="submit" className="h-12 rounded-2xl bg-herb font-semibold text-white">
            Adapt this recipe
          </button>
        </form>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto pb-4">
        {error ? <p className="text-sm text-[#9a3412]">{error}</p> : null}
        {recipes === null ? <p className="text-muted">Loading saved recipes…</p> : null}
        {recipes && recipes.length === 0 ? (
          <p className="rounded-3xl border border-dashed border-[#d9d0c3] px-5 py-8 text-center text-muted">
            Save a Reel first, then adapt it here.
          </p>
        ) : null}
        <ul className="space-y-3">
          {(recipes ?? []).map((recipe) => (
            <li key={recipe.id} className="rounded-3xl bg-card p-4 ring-1 ring-black/5">
              <h2 className="text-xl font-semibold">{recipe.title}</h2>
              <div className="mt-3 flex justify-end gap-2">
                <Link href={`/recipes/${recipe.id}`} className="h-10 rounded-2xl bg-paper px-3 text-sm font-semibold leading-10 ring-1 ring-black/10">
                  View card
                </Link>
                <Link href={`/recipes/${recipe.id}?adapt=1`} className="h-10 rounded-2xl bg-herb px-3 text-sm font-semibold leading-10 text-white">
                  Adapt
                </Link>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
