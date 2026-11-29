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
type EntryKind = "import" | "manual" | "sample";

const DRAFT_STORAGE_KEY = "pantry_add_recipe_draft_v1";

const MANUAL_TEMPLATE: ExtractedRecipe = {
  title: "",
  creator_handle: null,
  prep_time_minutes: 20,
  servings: 2,
  ingredients: [{ name: "", quantity: "", unit: "g", role: "core" }],
  steps: [{ step_number: 1, instruction: "", timing_minutes: null }],
  tags: [],
  extraction_status: "complete",
  missing_fields: [],
  source_type: "manual",
};

const SAMPLE_RECIPE: ExtractedRecipe = {
  title: "15-Minute Garlic Butter Chicken",
  creator_handle: null,
  prep_time_minutes: 15,
  servings: 2,
  ingredients: [
    { name: "chicken breast", quantity: "300", unit: "g", role: "core" },
    { name: "butter", quantity: "30", unit: "g", role: "flexible" },
    { name: "garlic", quantity: "3", unit: "count", role: "core" },
    { name: "lemon", quantity: "1", unit: "count", role: "flexible" },
    { name: "olive oil", quantity: "15", unit: "ml", role: "flexible" },
    { name: "parsley", quantity: "10", unit: "g", role: "garnish" },
  ],
  steps: [
    {
      step_number: 1,
      instruction: "Cut the chicken into bite-sized pieces and season generously with salt and pepper.",
      timing_minutes: 3,
    },
    {
      step_number: 2,
      instruction: "Sear the chicken in olive oil over medium-high heat until golden and cooked through.",
      timing_minutes: 8,
    },
    {
      step_number: 3,
      instruction: "Lower the heat, stir in the butter, minced garlic, and lemon juice until glossy, and finish with parsley.",
      timing_minutes: 4,
    },
  ],
  tags: ["High protein", "Quick dinners"],
  extraction_status: "complete",
  missing_fields: [],
  source_type: "sample",
};

function isHttpUrl(value: string) {
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:";
  } catch {
    return false;
  }
}

type PersistedDraft = {
  url: string;
  phase: Phase;
  entryKind: EntryKind;
  fallbackCaption: string;
  fallbackMessage: string;
  fallbackReason: string | null;
  fallbackRequestId: string | null;
  recipe: ExtractedRecipe | null;
  rawCaption: string | null;
};

function clearPersistedDraft() {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.removeItem(DRAFT_STORAGE_KEY);
  } catch {
    // Ignore storage errors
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
  const [extractStep, setExtractStep] = useState<0 | 1>(0);
  const [entryKind, setEntryKind] = useState<EntryKind>("import");
  const [fallbackCaption, setFallbackCaption] = useState("");
  const [fallbackReason, setFallbackReason] = useState<string | null>(null);
  const [fallbackRequestId, setFallbackRequestId] = useState<string | null>(null);
  const [fallbackMessage, setFallbackMessage] = useState(
    "Could not auto-extract Reel. Paste the caption or upload screenshots instead.",
  );
  const [recipe, setRecipe] = useState<ExtractedRecipe | null>(null);
  const [duplicateInfo, setDuplicateInfo] = useState<{ id?: string; title: string } | null>(null);
  const [rawCaption, setRawCaption] = useState<string | null>(null);
  const [fallbackBusy, setFallbackBusy] = useState(false);

  // Restore draft from sessionStorage when opening /add without a new URL query.
  useEffect(() => {
    if (initialUrl) return;
    const timer = window.setTimeout(() => {
      try {
        const raw = sessionStorage.getItem(DRAFT_STORAGE_KEY);
        if (!raw) return;
        const saved = JSON.parse(raw) as Partial<PersistedDraft>;
        if (saved.url) setUrl(saved.url);
        if (saved.fallbackCaption) setFallbackCaption(saved.fallbackCaption);
        if (saved.fallbackMessage) setFallbackMessage(saved.fallbackMessage);
        if (saved.fallbackReason) setFallbackReason(saved.fallbackReason);
        if (saved.fallbackRequestId) setFallbackRequestId(saved.fallbackRequestId);
        if (saved.entryKind) setEntryKind(saved.entryKind);
        if (saved.phase === "editing" && saved.recipe) {
          setRecipe(saved.recipe);
          setRawCaption(saved.rawCaption ?? null);
          setPhase("editing");
        } else if (saved.phase === "fallback") {
          setPhase("fallback");
        }
      } catch {
        // Ignore malformed drafts
      }
    }, 0);
    return () => window.clearTimeout(timer);
  }, [initialUrl]);

  // Persist in-progress drafts across tab switches / errors.
  useEffect(() => {
    if (phase === "extracting" || phase === "duplicate") return;
    if (phase === "idle" && !url && !fallbackCaption) return;
    try {
      const snapshot: PersistedDraft = {
        url,
        phase,
        entryKind,
        fallbackCaption,
        fallbackMessage,
        fallbackReason,
        fallbackRequestId,
        recipe,
        rawCaption,
      };
      sessionStorage.setItem(DRAFT_STORAGE_KEY, JSON.stringify(snapshot));
    } catch {
      // Ignore storage quota errors
    }
  }, [url, phase, entryKind, fallbackCaption, fallbackMessage, fallbackReason, fallbackRequestId, recipe, rawCaption]);

  // Step-by-step progress stages while extracting.
  useEffect(() => {
    if (phase !== "extracting") return;
    const resetTimer = window.setTimeout(() => setExtractStep(0), 0);
    const stepTimer = window.setTimeout(() => setExtractStep(1), 3500);
    return () => {
      window.clearTimeout(resetTimer);
      window.clearTimeout(stepTimer);
    };
  }, [phase]);

  useEffect(() => {
    if (!initialUrl || profileLoading) return;
    let cancelled = false;
    ingestUrl(initialUrl, customCategories)
      .then((result) => {
        if (cancelled) return;
        if (result.status === "ok") {
          setEntryKind("import");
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
        setFallbackReason(result.fallback_reason ?? null);
        setFallbackRequestId(result.request_id ?? null);
        setFallbackMessage(result.message);
        setPhase("fallback");
      })
      .catch((error: Error) => {
        if (cancelled) return;
        setFallbackReason("video_unavailable");
        setFallbackRequestId(null);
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
        setEntryKind("import");
        setRecipe(result.recipe);
        setRawCaption(result.raw_caption ?? caption);
        setPhase("editing");
        return;
      }
      if (result.status === "needs_fallback") {
        setFallbackReason(result.fallback_reason ?? "parse_failed");
        setFallbackRequestId(result.request_id ?? null);
        setFallbackMessage(result.message);
      }
    } catch (error) {
      setFallbackReason("parse_failed");
      setFallbackMessage(error instanceof Error ? error.message : "Could not read that caption.");
    } finally {
      setFallbackBusy(false);
    }
  }

  function openManualBuilder() {
    setEntryKind("manual");
    setRecipe({
      ...MANUAL_TEMPLATE,
      ingredients: MANUAL_TEMPLATE.ingredients.map((i) => ({ ...i })),
      steps: MANUAL_TEMPLATE.steps.map((s) => ({ ...s })),
    });
    setRawCaption(null);
    setPhase("editing");
  }

  function openSampleRecipe() {
    setEntryKind("sample");
    setRecipe({
      ...SAMPLE_RECIPE,
      ingredients: SAMPLE_RECIPE.ingredients.map((i) => ({ ...i })),
      steps: SAMPLE_RECIPE.steps.map((s) => ({ ...s })),
    });
    setRawCaption(null);
    setPhase("editing");
  }

  function resetToIdle() {
    clearPersistedDraft();
    setUrl("");
    setFallbackCaption("");
    setFallbackReason(null);
    setFallbackRequestId(null);
    setRecipe(null);
    setRawCaption(null);
    setEntryKind("import");
    setPhase("idle");
    if (initialUrl) {
      router.replace("/add");
    }
  }

  return (
    <Shell width="narrow">
      <div className="flex items-center justify-between">
        <Link href="/?view=library" className="text-sm font-semibold text-herb">
          ← Library
        </Link>
        {phase !== "idle" && phase !== "extracting" ? (
          <button
            type="button"
            onClick={resetToIdle}
            className="text-sm font-semibold text-muted hover:text-ink"
          >
            Start over
          </button>
        ) : null}
      </div>

      <div className="mt-4">
        {phase === "idle" ? (
          <div className="space-y-4">
            <form onSubmit={submitUrl} className="rounded-3xl bg-card p-5 ring-1 ring-black/5">
              <h1 className="font-serif text-4xl">Add a recipe</h1>
              <p className="mt-2 text-muted">
                Paste an Instagram Reel link, paste a caption, or start from scratch.
              </p>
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
                  setFallbackReason(null);
                  setFallbackRequestId(null);
                  setFallbackMessage("Paste the caption, drop in screenshots, or both.");
                  setPhase("fallback");
                }}
                className="mt-2 h-11 w-full rounded-2xl text-sm font-semibold text-herb"
              >
                Paste caption or screenshots instead
              </button>
            </form>

            <div className="grid gap-3 sm:grid-cols-2">
              <button
                type="button"
                onClick={openManualBuilder}
                className="flex flex-col items-start rounded-3xl bg-card p-4 text-left ring-1 ring-black/5 hover:ring-herb/40 transition-shadow"
              >
                <span className="rounded-full bg-[#f6f1e8] px-2.5 py-0.5 text-xs font-semibold text-muted">
                  Manual entry
                </span>
                <span className="mt-2 font-serif text-xl font-medium text-ink">Write recipe manually</span>
                <span className="mt-1 text-xs text-muted">
                  Type your own dish with ingredients, amounts, and steps.
                </span>
              </button>

              <button
                type="button"
                onClick={openSampleRecipe}
                className="flex flex-col items-start rounded-3xl bg-card p-4 text-left ring-1 ring-black/5 hover:ring-herb/40 transition-shadow"
              >
                <span className="rounded-full bg-[#e7f3ef] px-2.5 py-0.5 text-xs font-semibold text-herb">
                  Sample Recipe
                </span>
                <span className="mt-2 font-serif text-xl font-medium text-ink">Try a Sample Recipe</span>
                <span className="mt-1 text-xs text-muted">
                  Preload 15-Minute Garlic Butter Chicken to test adapting &amp; cooking.
                </span>
              </button>
            </div>
          </div>
        ) : null}

        {phase === "extracting" ? (
          <div role="status" className="rounded-3xl bg-card px-5 py-10 text-center ring-1 ring-black/5">
            <div className="mx-auto h-10 w-10 animate-spin rounded-full border-2 border-herb border-t-transparent" />
            <p className="mt-4 font-serif text-3xl">
              {extractStep === 0 ? "Fetching Reel..." : "Extracting ingredients & steps..."}
            </p>
            <div className="mx-auto mt-4 flex max-w-xs items-center justify-center gap-2 text-xs font-semibold">
              <span className={extractStep === 0 ? "text-herb" : "text-muted"}>1. Fetching Reel</span>
              <span className="text-muted">→</span>
              <span className={extractStep === 1 ? "text-herb" : "text-muted"}>2. Extracting recipe</span>
            </div>
            <p className="mt-3 text-sm text-muted">Keep this tab open while we read the video and caption.</p>
          </div>
        ) : null}

        {phase === "fallback" ? (
          <FallbackIngest
            message={fallbackMessage}
            reason={fallbackReason}
            requestId={fallbackRequestId}
            busy={fallbackBusy}
            initialCaption={fallbackCaption}
            onCaptionChange={setFallbackCaption}
            onSubmit={submitFallback}
            onManualCreate={openManualBuilder}
            onLoadSample={openSampleRecipe}
          />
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
                onClick={resetToIdle}
                className="rounded-2xl bg-[#efeae2] px-5 py-3 text-sm font-semibold text-ink hover:opacity-90"
              >
                Add a different recipe
              </button>
            </div>
          </div>
        ) : null}

        {phase === "editing" && recipe ? (
          <div className="space-y-3">
            {entryKind === "sample" ? (
              <div className="flex items-center justify-between gap-2 rounded-2xl bg-[#e7f3ef] px-4 py-2.5 text-sm text-herb">
                <div>
                  <span className="mr-2 inline-block rounded-full bg-herb px-2.5 py-0.5 text-xs font-semibold text-white">
                    Sample Recipe
                  </span>
                  <span className="font-medium">Save this sample card to try pantry adaptation and cooking deductions.</span>
                </div>
              </div>
            ) : entryKind === "manual" ? (
              <div className="rounded-2xl bg-[#f6f1e8] px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-muted">
                Manual recipe card
              </div>
            ) : null}
            <EditableRecipeCard
              initial={recipe}
              sourceUrl={entryKind === "import" ? url || initialUrl || null : null}
              rawCaption={rawCaption}
              sourceType={
                entryKind === "sample"
                  ? "sample"
                  : entryKind === "manual"
                    ? "manual"
                    : /instagram\.com|instagr\.am/i.test(url || initialUrl || "")
                      ? "instagram"
                      : "manual"
              }
              onCancel={resetToIdle}
              onSaved={(saved) => {
                clearPersistedDraft();
                router.push(`/recipes/${saved.id}`);
              }}
            />
          </div>
        ) : null}
      </div>
    </Shell>
  );
}
