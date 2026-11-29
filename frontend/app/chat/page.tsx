"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { listPantry, listRecipes, saveAdaptation, saveRecipe, sendChatMessage } from "@/lib/api";
import type {
  AdaptationDiff,
  ChatMessage,
  ChatMode,
  PantryDishSuggestion,
  UnifiedChatResponse,
} from "@/lib/adapt";
import { createInitialModeState, type ThreadEntry } from "@/lib/chatState";
import { formatRecipeTime } from "@/lib/time";
import type { PantryItem } from "@/lib/pantry";
import type { SavedRecipe } from "@/lib/types";
import { Brand } from "@/components/Shell";
import { useToast } from "@/components/ToastProvider";

const PANTRY_STARTERS = [
  "Quick 20-min dinner using use-soon items",
  "High-protein meal from my fridge",
  "Comforting vegetarian dinner tonight",
];

const ADAPT_STARTERS = [
  "Swap missing ingredients with what I have",
  "Scale to 2 servings and boost protein",
  "Use Greek yogurt instead of heavy cream",
];

export default function ChatPage() {
  const { toast } = useToast();
  const [mode, setMode] = useState<ChatMode>("pantry_cook");
  const [recipes, setRecipes] = useState<SavedRecipe[] | null>(null);
  const [pantryItems, setPantryItems] = useState<PantryItem[] | null>(null);
  const [recipeId, setRecipeId] = useState("");
  const [input, setInput] = useState("");
  const [thread, setThread] = useState<ThreadEntry[]>([]);
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([]);
  const [currentAdaptation, setCurrentAdaptation] = useState<AdaptationDiff | null>(null);
  const [isSending, setIsSending] = useState(false);
  const [error, setError] = useState("");
  const [savedSuggestionMap, setSavedSuggestionMap] = useState<Record<string, string>>({});
  const [savingKey, setSavingKey] = useState<string | null>(null);
  const [expandedCards, setExpandedCards] = useState<Record<string, boolean>>({});
  const sendLockRef = useRef(false);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      listRecipes().catch(() => [] as SavedRecipe[]),
      listPantry().catch(() => [] as PantryItem[]),
    ]).then(([loadedRecipes, loadedPantry]) => {
      if (cancelled) return;
      setRecipes(loadedRecipes);
      setPantryItems(loadedPantry);
      if (loadedRecipes.length === 1) {
        setRecipeId(loadedRecipes[0].id);
      }
      if (loadedRecipes.length === 0) {
        setMode("pantry_cook");
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [thread.length, isSending]);

  const activePantryItems = (pantryItems ?? []).filter((item) => {
    const status = (item.stock_status || "").toLowerCase();
    if (status === "out") return false;
    if (
      item.tracking_mode === "exact" &&
      item.quantity !== undefined &&
      item.quantity !== null &&
      item.quantity !== "" &&
      Number(item.quantity) <= 0
    ) {
      return false;
    }
    return true;
  });
  const useSoonCount = new Set(
    activePantryItems
      .filter((item) => Boolean(item.use_soon))
      .map((item) => item.name.trim().toLowerCase())
      .filter(Boolean),
  ).size;
  const hasSavedRecipes = (recipes?.length ?? 0) > 0;

  function switchMode(nextMode: ChatMode) {
    if (nextMode === mode) {
      setError("");
      return;
    }
    const reset = createInitialModeState(nextMode, recipes ?? []);
    setMode(reset.mode);
    setInput(reset.input);
    setError(reset.error);
    setRecipeId(reset.recipeId);
    setCurrentAdaptation(reset.currentAdaptation);
    setThread(reset.thread);
    setChatHistory(reset.chatHistory);
  }

  async function submitPrompt(rawText: string) {
    const trimmed = rawText.trim();
    if (!trimmed || sendLockRef.current) return;
    if (mode === "adapt_saved" && !hasSavedRecipes) {
      setError("Save or import a recipe first, or switch to Cook with my pantry.");
      return;
    }
    if (mode === "adapt_saved" && !recipeId) {
      setError("Choose a saved recipe to adapt.");
      return;
    }

    sendLockRef.current = true;
    setIsSending(true);
    setError("");
    setInput("");

    const userEntryId = crypto.randomUUID();
    setThread((prev) => [...prev, { id: userEntryId, kind: "user", content: trimmed }]);

    try {
      const response = await sendChatMessage({
        message: trimmed,
        mode,
        recipeId: mode === "adapt_saved" ? recipeId : null,
        chatHistory,
        currentAdaptation: mode === "adapt_saved" ? currentAdaptation : null,
      });

      const nextHistory: ChatMessage[] = [
        ...chatHistory,
        { role: "user", content: trimmed },
        { role: "assistant", content: response.assistant_reply },
      ];
      setChatHistory(nextHistory);
      if (response.adaptation) {
        setCurrentAdaptation(response.adaptation);
      }

      setThread((prev) => [
        ...prev,
        {
          id: crypto.randomUUID(),
          kind: "assistant",
          payload: response,
          prompt: trimmed,
        },
      ]);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not reach Kitchen Chat right now.";
      setThread((prev) => prev.filter((item) => item.id !== userEntryId));
      setInput(trimmed);
      setError(message);
    } finally {
      setIsSending(false);
      sendLockRef.current = false;
    }
  }

  async function handleSaveAiSuggestion(cardKey: string, suggestion: PantryDishSuggestion) {
    if (savingKey) return;
    setSavingKey(cardKey);
    try {
      const saved = await saveRecipe({
        title: suggestion.title,
        creator_handle: null,
        prep_time_minutes: suggestion.prep_time_minutes,
        cook_time_minutes: suggestion.cook_time_minutes ?? null,
        total_time_minutes: suggestion.total_time_minutes ?? null,
        servings: suggestion.servings || 2,
        ingredients: suggestion.ingredients,
        steps: suggestion.steps,
        tags: suggestion.tags,
        extraction_status: "complete",
        missing_fields: [],
        source_url: null,
        raw_caption: suggestion.summary || null,
        source_type: "ai_suggestion",
      });
      setSavedSuggestionMap((prev) => ({ ...prev, [cardKey]: saved.id }));
      setRecipes((prev) => [saved, ...(prev ?? [])]);
      if (!recipeId) setRecipeId(saved.id);
      toast(`Saved "${saved.title}" to your recipes.`, "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not save recipe.", "error");
    } finally {
      setSavingKey(null);
    }
  }

  async function handleSaveAdaptedVersion(cardKey: string, payload: UnifiedChatResponse, prompt: string) {
    if (!payload.recipe_id || !payload.adaptation || savingKey) return;
    setSavingKey(cardKey);
    try {
      await saveAdaptation(payload.recipe_id, payload.adaptation, prompt);
      setSavedSuggestionMap((prev) => ({ ...prev, [cardKey]: payload.recipe_id ?? "saved" }));
      toast("Saved adapted version to this recipe.", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not save adapted version.", "error");
    } finally {
      setSavingKey(null);
    }
  }

  const starters = mode === "pantry_cook" ? PANTRY_STARTERS : ADAPT_STARTERS;

  return (
    <div className="mx-auto flex h-[calc(100dvh-4rem)] w-full max-w-3xl flex-col px-4 pt-5">
      <div className="shrink-0">
        <Brand />
        <header className="mt-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wider text-muted">Kitchen chat</p>
              <h1 className="mt-0.5 font-serif text-3xl tracking-tight">
                {mode === "pantry_cook" ? "Cook with my pantry" : "Adapt a saved recipe"}
              </h1>
            </div>
            {pantryItems !== null ? (
              <Link
                href="/pantry"
                className="rounded-full bg-card px-3 py-1.5 text-xs font-semibold text-muted ring-1 ring-black/10 hover:text-ink"
              >
                {pantryItems.length} pantry {pantryItems.length === 1 ? "item" : "items"}
                {useSoonCount > 0 ? ` · ${useSoonCount} use soon` : ""}
              </Link>
            ) : null}
          </div>

          <div
            role="tablist"
            aria-label="Chat mode"
            className="mt-3 grid grid-cols-2 gap-1.5 rounded-2xl bg-card p-1 ring-1 ring-black/10"
          >
            <button
              type="button"
              role="tab"
              aria-selected={mode === "pantry_cook"}
              onClick={() => switchMode("pantry_cook")}
              className={`h-10 rounded-xl px-3 text-sm font-semibold transition ${
                mode === "pantry_cook" ? "bg-herb text-white shadow-sm" : "text-muted hover:text-ink"
              }`}
            >
              Cook with my pantry
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "adapt_saved"}
              onClick={() => switchMode("adapt_saved")}
              className={`h-10 rounded-xl px-3 text-sm font-semibold transition ${
                mode === "adapt_saved" ? "bg-herb text-white shadow-sm" : "text-muted hover:text-ink"
              }`}
            >
              Adapt a saved recipe
            </button>
          </div>
        </header>

        {mode === "adapt_saved" ? (
          <div className="mt-3">
            {recipes && recipes.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-[#d9d0c3] bg-card/70 px-4 py-3 text-sm text-muted">
                You don&apos;t have any saved recipes yet.{" "}
                <Link href="/add" className="font-semibold text-herb underline underline-offset-2">
                  Import a Reel, write one manually, or load a sample recipe
                </Link>{" "}
                — or use{" "}
                <button
                  type="button"
                  onClick={() => switchMode("pantry_cook")}
                  className="font-semibold text-ink underline underline-offset-2"
                >
                  Cook with my pantry
                </button>{" "}
                right now.
              </div>
            ) : (
              <div className="flex items-center gap-2">
                <select
                  aria-label="Saved recipe"
                  value={recipeId}
                  onChange={(event) => {
                    setRecipeId(event.target.value);
                    setCurrentAdaptation(null);
                    setError("");
                  }}
                  className="h-11 min-w-0 flex-1 rounded-2xl bg-card px-3 text-sm font-medium ring-1 ring-black/10"
                >
                  <option value="">Choose a saved recipe…</option>
                  {(recipes ?? []).map((recipe) => (
                    <option key={recipe.id} value={recipe.id}>
                      {recipe.title}
                    </option>
                  ))}
                </select>
                {recipeId ? (
                  <Link
                    href={`/recipes/${recipeId}`}
                    className="inline-flex h-11 shrink-0 items-center rounded-2xl bg-card px-3 text-xs font-semibold ring-1 ring-black/10"
                  >
                    View card
                  </Link>
                ) : null}
              </div>
            )}
          </div>
        ) : null}
      </div>

      <div className="mt-3 min-h-0 flex-1 overflow-y-auto pb-4">
        {error ? (
          <p role="alert" className="mb-3 rounded-2xl bg-[#fef2f2] px-4 py-2.5 text-sm font-medium text-[#9a3412]">
            {error}
          </p>
        ) : null}

        {thread.length === 0 ? (
          <div className="space-y-4">
            <div className="rounded-3xl bg-card p-4 ring-1 ring-black/5">
              <p className="text-sm text-muted">
                {mode === "pantry_cook"
                  ? "Ask what to make from the groceries you already have. Ideas prioritize your use-soon items and kitchen rules, and are clearly badged as AI Suggestions."
                  : "Pick one of your saved recipes and ask for ingredient swaps, serving changes, or heat/technique adjustments."}
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                {starters.map((chip) => (
                  <button
                    key={chip}
                    type="button"
                    disabled={isSending || (mode === "adapt_saved" && !hasSavedRecipes)}
                    onClick={() => void submitPrompt(chip)}
                    className="rounded-full bg-paper px-3.5 py-2 text-left text-xs font-semibold text-ink ring-1 ring-black/10 transition hover:bg-herb/10 disabled:opacity-50"
                  >
                    {chip}
                  </button>
                ))}
              </div>
            </div>

            {mode === "adapt_saved" && hasSavedRecipes ? (
              <div className="space-y-2.5">
                <p className="text-xs font-semibold uppercase tracking-wider text-muted">Your saved recipes</p>
                <ul className="space-y-2.5">
                  {(recipes ?? []).map((recipe) => (
                    <li
                      key={recipe.id}
                      className="flex items-center justify-between gap-3 rounded-3xl bg-card p-4 ring-1 ring-black/5"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-herb ring-1 ring-emerald-700/15">
                            Saved Recipe
                          </span>
                          {recipe.creator_handle ? (
                            <span className="text-xs text-muted">@{recipe.creator_handle.replace(/^@/, "")}</span>
                          ) : null}
                        </div>
                        <h2 className="mt-1 truncate text-base font-semibold">{recipe.title}</h2>
                      </div>
                      <div className="flex shrink-0 gap-2">
                        <button
                          type="button"
                          onClick={() => setRecipeId(recipe.id)}
                          className={`h-9 rounded-xl px-3 text-xs font-semibold ring-1 ring-black/10 ${
                            recipeId === recipe.id ? "bg-herb text-white" : "bg-paper text-ink"
                          }`}
                        >
                          {recipeId === recipe.id ? "Selected" : "Select"}
                        </button>
                        <Link
                          href={`/recipes/${recipe.id}?adapt=1`}
                          className="inline-flex h-9 items-center rounded-xl bg-paper px-3 text-xs font-semibold ring-1 ring-black/10"
                        >
                          Full view
                        </Link>
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        ) : (
          <div className="space-y-4">
            {thread.map((entry) => {
              if (entry.kind === "user") {
                return (
                  <div key={entry.id} className="flex justify-end">
                    <div className="max-w-[85%] rounded-3xl rounded-br-lg bg-herb px-4 py-3 text-sm font-medium text-white">
                      {entry.content}
                    </div>
                  </div>
                );
              }

              const { payload, prompt } = entry;
              return (
                <div key={entry.id} className="space-y-3">
                  <div className="rounded-3xl rounded-bl-lg bg-card p-4 ring-1 ring-black/5">
                    <p className="text-sm leading-relaxed text-ink">{payload.assistant_reply}</p>
                    {payload.clarifying_question ? (
                      <p className="mt-2 rounded-2xl bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900 ring-1 ring-amber-700/15">
                        Quick check: {payload.clarifying_question}
                      </p>
                    ) : null}
                  </div>

                  {payload.adaptation ? (
                    <div className="rounded-3xl bg-card p-4 ring-1 ring-black/10">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-herb ring-1 ring-emerald-700/20">
                          Saved Recipe · Adapted
                        </span>
                        {payload.recipe_id ? (
                          <Link
                            href={`/recipes/${payload.recipe_id}?adapt=1`}
                            className="text-xs font-semibold text-herb underline underline-offset-2"
                          >
                            Open recipe card
                          </Link>
                        ) : null}
                      </div>
                      <h3 className="mt-2 font-serif text-xl">{payload.adaptation.adapted_title}</h3>
                      {payload.adaptation.ingredient_changes.length > 0 ? (
                        <ul className="mt-3 space-y-1.5 text-xs text-ink">
                          {payload.adaptation.ingredient_changes.map((chg, idx) => (
                            <li key={idx} className="rounded-xl bg-paper px-3 py-2">
                              <span className="font-semibold uppercase text-herb">{chg.action}:</span>{" "}
                              {chg.original}
                              {chg.replacement ? ` → ${chg.replacement}` : ""}
                              {chg.quantity ? ` (${chg.quantity})` : ""} —{" "}
                              <span className="text-muted">{chg.role_reasoning}</span>
                            </li>
                          ))}
                        </ul>
                      ) : null}
                      {payload.adaptation.step_changes.length > 0 ? (
                        <ul className="mt-2 space-y-1.5 text-xs text-ink">
                          {payload.adaptation.step_changes.map((step) => (
                            <li key={step.step_number} className="rounded-xl bg-paper px-3 py-2">
                              <span className="font-semibold">Step {step.step_number}:</span>{" "}
                              {step.updated_instruction}
                              {step.timing_delta ? (
                                <span className="ml-1 font-semibold text-herb">({step.timing_delta})</span>
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      ) : null}
                      <div className="mt-3 flex flex-wrap justify-end gap-2">
                        {savedSuggestionMap[`adapt-${entry.id}`] ? (
                          <span className="inline-flex h-9 items-center rounded-xl bg-emerald-50 px-3 text-xs font-semibold text-herb">
                            Saved to recipe versions
                          </span>
                        ) : (
                          <button
                            type="button"
                            disabled={savingKey === `adapt-${entry.id}`}
                            onClick={() => void handleSaveAdaptedVersion(`adapt-${entry.id}`, payload, prompt)}
                            className="h-9 rounded-xl bg-herb px-3.5 text-xs font-semibold text-white disabled:opacity-50"
                          >
                            {savingKey === `adapt-${entry.id}` ? "Saving…" : "Save adapted version"}
                          </button>
                        )}
                      </div>
                    </div>
                  ) : (
                    payload.suggestions.map((dish, idx) => {
                      const cardKey = `${entry.id}-${idx}`;
                      const savedId = savedSuggestionMap[cardKey];
                      const isExpanded = Boolean(expandedCards[cardKey]);
                      const isAi = dish.source_type === "ai_suggestion";

                      return (
                        <article key={cardKey} className="rounded-3xl bg-card p-4 ring-1 ring-black/10">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span
                              className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ${
                                isAi
                                  ? "bg-amber-50 text-amber-900 ring-amber-700/20"
                                  : "bg-emerald-50 text-herb ring-emerald-700/20"
                              }`}
                            >
                              {isAi ? "AI Suggestion" : "Saved Recipe"}
                            </span>
                            <div className="flex items-center gap-2 text-xs text-muted">
                              {formatRecipeTime(dish) ? <span>{formatRecipeTime(dish)}</span> : null}
                              <span>· {dish.servings || 2} servings</span>
                            </div>
                          </div>

                          <h3 className="mt-2 font-serif text-xl">{dish.title}</h3>
                          <p className="mt-1 text-sm text-muted">{dish.summary}</p>

                          {dish.use_soon_used.length > 0 ? (
                            <p className="mt-2 text-xs font-semibold text-amber-800">
                              Uses soon: {dish.use_soon_used.join(", ")}
                            </p>
                          ) : null}

                          {dish.matched_pantry_items.length > 0 ? (
                            <p className="mt-1.5 text-xs text-ink">
                              <span className="font-semibold text-herb">In your pantry:</span>{" "}
                              {dish.matched_pantry_items.join(", ")}
                            </p>
                          ) : null}

                          {dish.optional_swaps_or_missing.length > 0 ? (
                            <p className="mt-1 text-xs text-muted">
                              <span className="font-semibold text-ink">Optional / swaps:</span>{" "}
                              {dish.optional_swaps_or_missing.join(", ")}
                            </p>
                          ) : null}

                          {dish.allergy_warnings.length > 0 ? (
                            <p className="mt-2 rounded-xl bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-900">
                              {dish.allergy_warnings.join(" · ")}
                            </p>
                          ) : null}

                          {isExpanded ? (
                            <div className="mt-3 space-y-3 border-t border-black/5 pt-3 text-xs">
                              <div>
                                <p className="font-semibold uppercase tracking-wider text-muted">Ingredients</p>
                                <ul className="mt-1.5 space-y-1">
                                  {dish.ingredients.map((ing, i) => (
                                    <li key={i} className="text-ink">
                                      • {[ing.quantity, ing.unit, ing.name].filter(Boolean).join(" ")}
                                    </li>
                                  ))}
                                </ul>
                              </div>
                              <div>
                                <p className="font-semibold uppercase tracking-wider text-muted">Steps</p>
                                <ol className="mt-1.5 space-y-1.5">
                                  {dish.steps.map((st) => (
                                    <li key={st.step_number} className="text-ink">
                                      <span className="font-semibold">{st.step_number}.</span> {st.instruction}
                                    </li>
                                  ))}
                                </ol>
                              </div>
                            </div>
                          ) : null}

                          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 pt-1">
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedCards((prev) => ({ ...prev, [cardKey]: !prev[cardKey] }))
                              }
                              className="h-9 rounded-xl bg-paper px-3 text-xs font-semibold text-ink ring-1 ring-black/10"
                            >
                              {isExpanded ? "Hide steps" : "View steps & ingredients"}
                            </button>

                            {savedId ? (
                              <Link
                                href={`/recipes/${savedId}`}
                                className="inline-flex h-9 items-center rounded-xl bg-emerald-50 px-3.5 text-xs font-semibold text-herb ring-1 ring-emerald-700/20"
                              >
                                Saved · Open card →
                              </Link>
                            ) : isAi ? (
                              <button
                                type="button"
                                disabled={savingKey === cardKey}
                                onClick={() => void handleSaveAiSuggestion(cardKey, dish)}
                                className="h-9 rounded-xl bg-herb px-3.5 text-xs font-semibold text-white disabled:opacity-50"
                              >
                                {savingKey === cardKey ? "Saving…" : "Save to my recipes"}
                              </button>
                            ) : dish.recipe_id ? (
                              <Link
                                href={`/recipes/${dish.recipe_id}`}
                                className="inline-flex h-9 items-center rounded-xl bg-herb px-3.5 text-xs font-semibold text-white"
                              >
                                Open recipe
                              </Link>
                            ) : null}
                          </div>
                        </article>
                      );
                    })
                  )}
                </div>
              );
            })}

            {isSending ? (
              <div className="rounded-3xl bg-card px-4 py-3 text-sm text-muted ring-1 ring-black/5">
                {mode === "pantry_cook"
                  ? "Checking your pantry & kitchen preferences…"
                  : "Adapting your saved recipe…"}
              </div>
            ) : null}
            <div ref={scrollEndRef} />
          </div>
        )}
      </div>

      <form
        className="shrink-0 border-t border-black/5 bg-paper pb-3 pt-2.5"
        onSubmit={(event) => {
          event.preventDefault();
          void submitPrompt(input);
        }}
      >
        <div className="flex gap-2">
          <input
            aria-label="Chat prompt"
            value={input}
            onChange={(event) => setInput(event.target.value)}
            placeholder={
              mode === "pantry_cook"
                ? "What can I cook tonight with my spinach and chicken?"
                : "Swap cream for Greek yogurt, 2 servings…"
            }
            className="h-12 min-w-0 flex-1 rounded-2xl bg-card px-4 text-sm ring-1 ring-black/10"
          />
          <button
            type="submit"
            disabled={isSending || !input.trim()}
            className="h-12 shrink-0 rounded-2xl bg-herb px-5 text-sm font-semibold text-white disabled:opacity-50"
          >
            {isSending ? "Thinking…" : "Ask"}
          </button>
        </div>
      </form>
    </div>
  );
}
