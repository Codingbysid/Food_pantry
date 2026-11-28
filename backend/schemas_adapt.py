from typing import Literal, Optional

from pydantic import BaseModel, Field

from schemas import Ingredient, RecipeStep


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


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AdaptRecipeRequest(BaseModel):
    user_message: str
    chat_history: list[ChatMessage] = Field(default_factory=list)
    current_adaptation: Optional[AdaptationDiffResponse] = None


class SaveAdaptationRequest(AdaptationDiffResponse):
    prompt_context: str = ""


class PostCookItem(BaseModel):
    pantry_item_id: str
    new_status: Literal["low", "out", "enough"]


class PostCookRequest(BaseModel):
    updates: list[PostCookItem] = Field(default_factory=list)
