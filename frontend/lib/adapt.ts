import type { Ingredient, RecipeStep } from "./types";

export type IngredientChange = {
  original: string;
  replacement: string | null;
  quantity: string | null;
  action: "swap" | "omit" | "scale" | "add";
  role_reasoning: string;
};

export type StepChange = {
  step_number: number;
  original_instruction: string;
  updated_instruction: string;
  timing_delta: string | null;
  reason: string;
};

export type AdaptationDiff = {
  adapted_title: string;
  servings: number | null;
  prep_time_minutes: number | null;
  cook_time_minutes?: number | null;
  total_time_minutes?: number | null;
  ingredient_changes: IngredientChange[];
  step_changes: StepChange[];
  adapted_ingredients: Ingredient[];
  adapted_steps: RecipeStep[];
  impact_summary: string;
  missing_for_shopping_list: string[];
  clarifying_question: string | null;
  allergy_warnings: string[];
};

export type SavedAdaptation = {
  id: string;
  parent_recipe_id: string;
  adapted_title: string;
  prompt_context: string;
  servings: number | null;
  prep_time_minutes: number | null;
  diff_payload: AdaptationDiff;
  adapted_ingredients: Ingredient[];
  adapted_steps: RecipeStep[];
  created_at: string;
};

export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
};

export type ChatMode = "pantry_cook" | "adapt_saved";

export type SuggestionSourceType = "ai_suggestion" | "saved_recipe";

export type PantryDishSuggestion = {
  title: string;
  prep_time_minutes: number | null;
  cook_time_minutes?: number | null;
  total_time_minutes?: number | null;
  servings: number;
  summary: string;
  matched_pantry_items: string[];
  use_soon_used: string[];
  optional_swaps_or_missing: string[];
  ingredients: Ingredient[];
  steps: RecipeStep[];
  tags: string[];
  allergy_warnings: string[];
  source_type: SuggestionSourceType;
  recipe_id?: string | null;
};

export type UnifiedChatResponse = {
  mode: ChatMode;
  source_type: SuggestionSourceType;
  recipe_id?: string | null;
  recipe_title?: string | null;
  assistant_reply: string;
  clarifying_question: string | null;
  suggestions: PantryDishSuggestion[];
  adaptation: (AdaptationDiff & { source_type?: SuggestionSourceType }) | null;
  pantry_count: number;
};

export type Recommendation = {
  recipe_id: string;
  title: string;
  creator_handle: string | null;
  prep_time_minutes: number | null;
  cook_time_minutes?: number | null;
  total_time_minutes?: number | null;
  servings: number | null;
  tags: string[];
  bucket: "ready_to_cook" | "works_with_swap" | "almost_there" | "needs_adaptation" | "check_quantities" | "unresolved" | "use_these_first";
  is_use_soon_priority: boolean;
  use_soon_matches: string[];
  matched_items: string[];
  missing_core: string[];
  missing_flexible: string[];
  missing_garnish: string[];
  missing_required: string[];
  swap_plan: string[];
  dietary_conflicts: string[];
  label_checks: string[];
  unresolved_reasons: string[];
  low_stock_warnings: string[];
  quantity_checks?: string[];
  quantity_shorts?: string[];
  why_it_works: string;
  what_changes: string;
  result_difference: string;
};

export type TonightBuckets = {
  ready_to_cook: Recommendation[];
  check_quantities?: Recommendation[];
  works_with_swap: Recommendation[];
  almost_there: Recommendation[];
  needs_adaptation: Recommendation[];
  unresolved: Recommendation[];
  use_these_first: Recommendation[];
};

const AMOUNT_WORDS = new Set([
  "cup",
  "cups",
  "tbsp",
  "tsp",
  "teaspoon",
  "tablespoon",
  "g",
  "kg",
  "ml",
  "oz",
  "lb",
  "clove",
  "cloves",
  "slice",
  "slices",
  "can",
  "cans",
]);

function ingredientPhrase(value: string) {
  const words = value
    .toLowerCase()
    .replace(/\([^)]*\)/g, " ")
    .replace(/[^a-z\s]/g, " ")
    .split(/\s+/)
    .filter(Boolean);
  while (words.length && (AMOUNT_WORDS.has(words[0]) || words[0].length === 1)) words.shift();
  return words.join(" ");
}

function namesOverlap(original: string, name: string) {
  const left = ingredientPhrase(original);
  const right = ingredientPhrase(name);
  return Boolean(left) && left === right;
}

export function syncAdaptedIngredients(currentIngredients: Ingredient[], changes: IngredientChange[]): Ingredient[] {
  const updated = currentIngredients.map((item) => ({ ...item }));

  for (const change of changes) {
    const nextName = (change.replacement ?? "").trim();
    const byOriginal = updated.findIndex((item) => namesOverlap(change.original, item.name));
    const byReplacement = nextName
      ? updated.findIndex((item) => ingredientPhrase(item.name) === ingredientPhrase(nextName))
      : -1;
    const matchIndex = byOriginal !== -1 ? byOriginal : byReplacement;

    if (change.action === "omit") {
      if (matchIndex !== -1) updated.splice(matchIndex, 1);
      continue;
    }

    const nextQuantity = (change.quantity ?? "").trim() || null;
    if (matchIndex !== -1) {
      updated[matchIndex] = {
        ...updated[matchIndex],
        name: nextName || updated[matchIndex].name,
        quantity: nextQuantity,
        unit: null,
      };
    } else if (nextName) {
      updated.push({
        name: nextName,
        quantity: nextQuantity,
        unit: null,
        role: change.action === "add" ? "flexible" : "core",
      });
    }
  }

  return updated;
}

export function syncAdaptedSteps(currentSteps: RecipeStep[], changes: StepChange[]): RecipeStep[] {
  const byNumber = new Map(changes.map((change) => [change.step_number, change]));
  const seen = new Set<number>();
  const synced = currentSteps.map((step) => {
    seen.add(step.step_number);
    const change = byNumber.get(step.step_number);
    return change ? { ...step, instruction: change.updated_instruction } : { ...step };
  });

  for (const change of changes) {
    if (!seen.has(change.step_number)) {
      synced.push({
        step_number: change.step_number,
        instruction: change.updated_instruction,
        timing_minutes: null,
      });
    }
  }

  return synced.sort((left, right) => left.step_number - right.step_number);
}

export function applyDiffEdits(diff: AdaptationDiff): AdaptationDiff {
  return {
    ...diff,
    adapted_ingredients: syncAdaptedIngredients(diff.adapted_ingredients ?? [], diff.ingredient_changes ?? []),
    adapted_steps: syncAdaptedSteps(diff.adapted_steps ?? [], diff.step_changes ?? []),
  };
}
