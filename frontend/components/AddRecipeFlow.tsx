"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ingestFallback, ingestUrl } from "@/lib/api";
import { useUserProfile } from "@/lib/useUserProfile";
import type { ExtractedRecipe } from "@/lib/types";
import { EditableRecipeCard } from "./EditableRecipeCard";
import { FallbackIngest } from "./FallbackIngest";
import { Shell } from "./Shell";

type Phase = "idle" | "extracting" | "fallback" | "editing" | "duplicate";

function isHttpUrl(value: string) {
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:";
  } catch {
    return false;
  }
}

export function AddRecipeFlow() {
  const params = useSearchParams();
  const initialUrl = params.get("url")?.trim() ?? "";
  return <AddRecipeSession key={initialUrl || "manual"} initialUrl={initialUrl} />;
}

function AddRecipeSession({ initialUrl }: { initialUrl: string }) {
  const router = useRouter();
  const { customCategories, loading: profileLoading } = useUserProfile();
  const [url, setUrl] = useState(initialUrl);
  const [urlError, setUrlError] = useState("");
  const [phase, setPhase] = useState<Phase>(initialUrl ? "extracting" : "idle");
  const [fallbackMessage, setFallbackMessage] = useState(
    "Could not auto-extract Reel. Paste the caption or upload screenshots instead.",
  );
  const [recipe, setRecipe] = useState<ExtractedRecipe | null>(null);
  const [duplicateInfo, setDuplicateInfo] = useState<{ id?: string; title: string } | null>(null);
  const [rawCaption, setRawCaption] = useState<string | null>(null);
  const [fallbackBusy, setFallbackBusy] = useState(false);

  useEffect(() => {
    if (!initialUrl || profileLoading) return;
    let cancelled = false;
    ingestUrl(initialUrl, customCategories)
      .then((result) => {
        if (cancelled) return;
        if (result.status === "ok") {
          setRecipe(result.recipe);
          setRawCaption(result.raw_caption);
          setPhase("editing");
          return;
        }
        if (result.status === "duplicate") {
          setDuplicateInfo({ id: result.recipe_id, title: result.recipe.title });
          setPhase("duplicate");
          return;
        }
        setFallbackMessage(result.message);
        setPhase("fallback");
      })
      .catch((error: Error) => {
        if (cancelled) return;
        setFallbackMessage(error.message);
        setPhase("fallback");
      });
    return () => {
      cancelled = true;
    };
  }, [customCategories, initialUrl, profileLoading]);

  function submitUrl(event: React.FormEvent) {
    event.preventDefault();
    const next = url.trim();
    if (!isHttpUrl(next)) {
      setUrlError("Paste a full Reel link, including https://");
      return;
    }
    router.push(`/add?url=${encodeURIComponent(next)}`);
  }

  async function submitFallback(caption: string, images: File[]) {
    setFallbackBusy(true);
    try {
      const result = await ingestFallback(caption, images, customCategories);
      if (result.status === "ok") {
        setRecipe(result.recipe);
        setRawCaption(result.raw_caption ?? caption);
        setPhase("editing");
        return;
      }
      setFallbackMessage(result.message);
    } catch (error) {
      setFallbackMessage(error instanceof Error ? error.message : "Could not read that caption.");
    } finally {
      setFallbackBusy(false);
    }
  }

  return (
    <Shell width="narrow">
      <Link href="/" className="text-sm font-semibold text-herb">
        ← Library
      </Link>

      <div className="mt-4">
        {phase === "idle" ? (
          <form onSubmit={submitUrl} className="rounded-3xl bg-card p-4 ring-1 ring-black/5">
            <h1 className="font-serif text-4xl">Add a recipe</h1>
            <p className="mt-2 text-muted">Paste a Reel link. If Instagram blocks the download, you can paste the caption instead.</p>
            <label htmlFor="add-url" className="mt-4 block text-sm font-semibold text-muted">
              Instagram URL
            </label>
            <input
              id="add-url"
              value={url}
              onChange={(event) => {
                setUrl(event.target.value);
                if (urlError) setUrlError("");
              }}
              inputMode="url"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              placeholder="https://www.instagram.com/reel/…"
              className="mt-2 h-12 w-full rounded-2xl bg-[#f6f1e8] px-3 text-base outline-none ring-1 ring-transparent focus:ring-herb"
            />
            {urlError ? (
              <p role="alert" className="mt-2 text-sm text-[#9a3412]">
                {urlError}
              </p>
            ) : null}
            <button type="submit" className="mt-4 h-12 w-full rounded-2xl bg-herb font-semibold text-white">
              Extract recipe
            </button>
            <button
              type="button"
              onClick={() => {
                setFallbackMessage("Paste the caption, drop in screenshots, or both.");
                setPhase("fallback");
              }}
              className="mt-2 h-11 w-full rounded-2xl text-sm font-semibold text-herb"
            >
              Paste a caption instead
            </button>
          </form>
        ) : null}

        {phase === "extracting" ? (
          <div role="status" className="rounded-3xl bg-card px-5 py-10 text-center ring-1 ring-black/5">
            <div className="mx-auto h-10 w-10 animate-spin rounded-full border-2 border-herb border-t-transparent" />
            <p className="mt-4 font-serif text-3xl">Extracting video & steps...</p>
            <p className="mt-2 text-muted">Keep this tab open. A Reel can take a minute to download.</p>
          </div>
        ) : null}

        {phase === "fallback" ? (
          <FallbackIngest message={fallbackMessage} busy={fallbackBusy} onSubmit={submitFallback} />
        ) : null}

        {phase === "duplicate" && duplicateInfo ? (
          <div className="rounded-3xl bg-card p-6 ring-1 ring-black/5">
            <span className="rounded-full bg-[#f6f1e8] px-3 py-1 text-xs font-semibold text-muted">
              Already saved
            </span>
            <h2 className="mt-3 font-serif text-3xl">{duplicateInfo.title}</h2>
            <p className="mt-2 text-sm text-muted">
              This Instagram Reel has already been added to your recipe collection.
            </p>
            <div className="mt-6 flex flex-wrap gap-3">
              {duplicateInfo.id ? (
                <Link
                  href={`/recipes/${duplicateInfo.id}`}
                  className="rounded-2xl bg-herb px-5 py-3 text-sm font-semibold text-white hover:opacity-90"
                >
                  Open existing recipe
                </Link>
              ) : null}
              <button
                type="button"
                onClick={() => {
                  setUrl("");
                  setPhase("idle");
                }}
                className="rounded-2xl bg-[#efeae2] px-5 py-3 text-sm font-semibold text-ink hover:opacity-90"
              >
                Add a different recipe
              </button>
            </div>
          </div>
        ) : null}

        {phase === "editing" && recipe ? (
          <EditableRecipeCard initial={recipe} sourceUrl={initialUrl || null} rawCaption={rawCaption} />
        ) : null}
      </div>
    </Shell>
  );
}
