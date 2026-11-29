export type IngredientRole = "core" | "flexible" | "garnish";

export type ExtractionStatus = "complete" | "needs_review";

export type RecipeSourceType = "ai_suggestion" | "instagram" | "manual" | "sample";

export type Ingredient = {
  name: string;
  quantity: string | null;
  unit: string | null;
  note?: string | null;
  role: IngredientRole;
};

export type RecipeStep = {
  step_number: number;
  instruction: string;
  timing_minutes: number | null;
};

export type ExtractedRecipe = {
  title: string;
  creator_handle: string | null;
  prep_time_minutes: number | null;
  cook_time_minutes?: number | null;
  total_time_minutes?: number | null;
  servings: number | null;
  ingredients: Ingredient[];
  steps: RecipeStep[];
  tags: string[];
  extraction_status: ExtractionStatus;
  missing_fields: string[];
  source_type?: RecipeSourceType | null;
};

export type RecipeDraft = ExtractedRecipe & {
  source_url: string | null;
  raw_caption: string | null;
};

export type SavedRecipe = RecipeDraft & {
  id: string;
  created_at: string;
  updated_at: string;
};

export type IngestResponse =
  | {
      status: "ok";
      recipe: ExtractedRecipe;
      raw_caption: string | null;
    }
  | {
      status: "duplicate";
      message: string;
      recipe: ExtractedRecipe;
      recipe_id?: string;
    }
  | {
      status: "needs_fallback";
      needs_fallback?: boolean;
      fallback_reason?: string;
      request_id?: string | null;
      error: string;
      message: string;
    };
