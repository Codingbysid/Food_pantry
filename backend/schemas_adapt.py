from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from schemas import Ingredient, RecipeStep
from services.recipe_time import reconcile_recipe_times


class IngredientChange(BaseModel):
    original: str = Field(..., description="Original ingredient name and amount")
    replacement: Optional[str] = Field(None, description="Replacement ingredient from pantry, or null if omitted")
    quantity: Optional[str] = Field(None, description="Adjusted quantity for the replacement or scaled item")
    action: Literal["swap", "omit", "scale", "add"]
    role_reasoning: str = Field(
        ..., description="Why this works based on the ingredient's culinary role (fat, acid, thickener, binder, etc.)"
    )


class StepChange(BaseModel):
    step_number: int
    original_instruction: str
    updated_instruction: str
    timing_delta: Optional[str] = Field(None, description="e.g., '+5 mins simmer' or '-2 mins'")
    reason: str = Field(..., description="Why the technique or timing had to change")


class AdaptationDiffResponse(BaseModel):
    adapted_title: str = Field(..., description="Short title reflecting the change, e.g., 'High-Protein No-Cream Pasta'")
    servings: Optional[int] = None
    prep_time_minutes: Optional[int] = None
    cook_time_minutes: Optional[int] = None
    total_time_minutes: Optional[int] = None
    ingredient_changes: list[IngredientChange] = Field(default_factory=list)
    step_changes: list[StepChange] = Field(default_factory=list)
    adapted_ingredients: list[Ingredient]
    adapted_steps: list[RecipeStep]
    impact_summary: str = Field(
        ..., description="Honest expectation of taste, texture, or richness differences"
    )
    missing_for_shopping_list: list[str] = Field(
        default_factory=list, description="Any required items still missing from the pantry"
    )
    clarifying_question: Optional[str] = Field(
        None,
        description="Ask ONE specific question if a swap is unreliable or depends on a label (e.g., sweetened vs unsweetened, salted vs unsalted)",
    )
    allergy_warnings: list[str] = Field(
        default_factory=list,
        description="Flag any unverified brand/product where allergy safety cannot be guaranteed",
    )

    @model_validator(mode="after")
    def sync_adapted_times(self):
        prep, cook, total = reconcile_recipe_times(
            self.prep_time_minutes,
            self.cook_time_minutes,
            self.adapted_steps,
            total_time_minutes=self.total_time_minutes,
        )
        self.prep_time_minutes = prep
        self.cook_time_minutes = cook
        self.total_time_minutes = total
        return self


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class AdaptRecipeRequest(BaseModel):
    user_message: str = Field(max_length=2000)
    chat_history: list[ChatMessage] = Field(default_factory=list, max_length=20)
    current_adaptation: Optional[AdaptationDiffResponse] = None


class PantryDishSuggestion(BaseModel):
    title: str = Field(..., description="Concrete dish title")
    prep_time_minutes: Optional[int] = None
    cook_time_minutes: Optional[int] = None
    total_time_minutes: Optional[int] = None
    servings: int = 2
    summary: str = Field(..., description="Why this works with the user's current pantry")
    matched_pantry_items: list[str] = Field(
        default_factory=list,
        description="Exact ingredients already available in the user's pantry",
    )
    use_soon_used: list[str] = Field(
        default_factory=list,
        description="Use-soon pantry items featured in this dish",
    )
    optional_swaps_or_missing: list[str] = Field(
        default_factory=list,
        description="Optional additions or easy swaps if the user wants extra flavor",
    )
    ingredients: list[Ingredient]
    steps: list[RecipeStep]
    tags: list[str] = Field(default_factory=list)
    allergy_warnings: list[str] = Field(default_factory=list)
    source_type: Literal["ai_suggestion", "saved_recipe"] = "ai_suggestion"

    @model_validator(mode="after")
    def sync_suggestion_times(self):
        prep, cook, total = reconcile_recipe_times(
            self.prep_time_minutes,
            self.cook_time_minutes,
            self.steps,
            total_time_minutes=self.total_time_minutes,
        )
        self.prep_time_minutes = prep
        self.cook_time_minutes = cook
        self.total_time_minutes = total
        return self


class PantryChatLLMResponse(BaseModel):
    assistant_reply: str = Field(..., description="Concise, helpful culinary response")
    suggestions: list[PantryDishSuggestion] = Field(
        default_factory=list,
        description="2 to 3 concrete dishes the user can cook right now from their pantry",
    )
    clarifying_question: Optional[str] = None


class UnifiedChatRequest(BaseModel):
    message: str = Field(max_length=2000)
    mode: Optional[Literal["pantry_cook", "adapt_saved"]] = None
    recipe_id: Optional[str] = None
    chat_history: list[ChatMessage] = Field(default_factory=list, max_length=20)
    current_adaptation: Optional[AdaptationDiffResponse] = None


class SaveAdaptationRequest(AdaptationDiffResponse):
    prompt_context: str = ""


class PostCookItem(BaseModel):
    pantry_item_id: str
    new_status: Literal["low", "out", "enough"]


class PostCookRequest(BaseModel):
    updates: list[PostCookItem] = Field(default_factory=list)
