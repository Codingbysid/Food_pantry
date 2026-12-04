from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from services.recipe_time import reconcile_recipe_times


class Ingredient(BaseModel):
    name: str = Field(max_length=160)
    quantity: Optional[str] = Field(
        None,
        max_length=40,
        description="Creator-stated amount, copied exactly. An estimate belongs in missing_fields with an Estimated: prefix, not as if the creator stated it.",
    )
    unit: Optional[str] = Field(None, max_length=20)
    note: Optional[str] = Field(
        None,
        max_length=300,
        description="Optional human-readable prep or size note (e.g. '1 medium, finely chopped') paired with numeric quantity+unit.",
    )
    role: Literal["core", "flexible", "garnish"] = Field(
        ..., description="core=dish fails without it, flexible=easily swapped, garnish=optional finish"
    )


class RecipeStep(BaseModel):
    step_number: int = Field(ge=1, le=200)
    instruction: str = Field(max_length=4000)
    timing_minutes: Optional[int] = Field(None, ge=0, le=1440)


class ExtractedRecipe(BaseModel):
    title: str = Field(max_length=200)
    creator_handle: Optional[str] = None
    prep_time_minutes: Optional[int] = None
    cook_time_minutes: Optional[int] = None
    total_time_minutes: Optional[int] = None
    servings: Optional[int] = None
    ingredients: list[Ingredient] = Field(max_length=80)
    steps: list[RecipeStep] = Field(max_length=60)
    tags: list[str] = Field(default_factory=list, max_length=20, description="Map to user categories where relevant")
    extraction_status: Literal["complete", "needs_review"]
    missing_fields: list[str] = Field(
        default_factory=list,
        max_length=30,
        description="Gaps and estimates. Estimates start with 'Estimated:' and name the value. Leave a value null only when a guess would change the dish.",
    )
    source_type: Optional[Literal["ai_suggestion", "instagram", "manual", "sample"]] = None

    @model_validator(mode="after")
    def sync_recipe_times(self):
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


class IngestUrlRequest(BaseModel):
    url: str
    user_categories: list[str] = Field(
        default_factory=lambda: [
            "High protein",
            "Quick dinners",
            "Meal prep",
            "Indian",
            "Indo-Chinese",
            "Breakfast",
            "Snacks",
            "Vegetarian",
            "Comfort food",
            "Desserts",
            "Want to try",
        ]
    )
    fallback_caption: Optional[str] = None


class RecipeCreate(BaseModel):
    source_url: Optional[str] = Field(None, max_length=300)
    creator_handle: Optional[str] = Field(None, max_length=80)
    title: str = Field(max_length=200)
    prep_time_minutes: Optional[int] = None
    cook_time_minutes: Optional[int] = None
    total_time_minutes: Optional[int] = None
    servings: Optional[int] = None
    ingredients: list[Ingredient] = Field(default_factory=list, max_length=80)
    steps: list[RecipeStep] = Field(default_factory=list, max_length=60)
    tags: list[str] = Field(default_factory=list, max_length=20)
    extraction_status: Literal["complete", "needs_review"] = "needs_review"
    missing_fields: list[str] = Field(default_factory=list, max_length=30)
    raw_caption: Optional[str] = Field(None, max_length=20_000)
    source_type: Optional[Literal["ai_suggestion", "instagram", "manual", "sample"]] = None

    @model_validator(mode="after")
    def align_status_with_gaps(self):
        # A card still missing creator details stays in review. Filled cards are complete.
        if self.missing_fields:
            self.extraction_status = "needs_review"
        else:
            self.extraction_status = "complete"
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
