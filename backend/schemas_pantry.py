from typing import Literal, Optional

from pydantic import BaseModel, Field

StorageLocation = Literal["fridge", "freezer", "pantry"]


class ParsedGroceryItem(BaseModel):
    name: str = Field(..., description="Normalized ingredient name, e.g., 'Greek yogurt', 'red onions'")
    quantity_label: Optional[str] = Field(
        "enough", description="Exact amount if visible (e.g., '500g', '6 eggs'), otherwise 'enough' or 'low'"
    )
    quantity: Optional[str | int | float] = None
    unit: Optional[str] = None
    storage: StorageLocation = Field(
        ..., description="Best default storage location for this item"
    )
    brand_variant: Optional[str] = Field(
        None, description="Only populate if a specific variant matters (e.g., 'unsweetened', 'low-fat', 'salted')"
    )
    use_soon: bool = Field(
        False, description="True if item is highly perishable (e.g., fresh herbs, berries, raw meat)"
    )


class ParsedGroceryResponse(BaseModel):
    suggested_destination: Literal["pantry", "shopping_list"] = Field(
        ...,
        description="Suggest 'shopping_list' if the input looks like a handwritten/typed to-buy list; suggest 'pantry' if it looks like groceries on a counter or a paid receipt.",
    )
    items: list[ParsedGroceryItem]


class PantryItemCreate(BaseModel):
    name: str
    quantity_label: Optional[str] = "enough"
    tracking_mode: Optional[Literal["exact", "approximate"]] = None
    quantity: Optional[str | int | float] = None
    unit: Optional[str] = None
    stock_status: Optional[Literal["enough", "low", "out", "unknown"]] = None
    low_stock_threshold: Optional[str | int | float] = None
    low_stock_unit: Optional[str] = None
    package_count: Optional[str | int | float] = None
    package_size: Optional[str | int | float] = None
    package_unit: Optional[str] = None
    storage: Literal["fridge", "freezer", "pantry"] = "pantry"
    brand_variant: Optional[str] = None
    is_staple: bool = False
    use_soon: bool = False
    expiry_date: Optional[str] = None  # YYYY-MM-DD


class PantryItemUpdate(BaseModel):
    name: Optional[str] = None
    quantity_label: Optional[str] = None
    tracking_mode: Optional[Literal["exact", "approximate"]] = None
    quantity: Optional[str | int | float] = None
    unit: Optional[str] = None
    stock_status: Optional[Literal["enough", "low", "out", "unknown"]] = None
    low_stock_threshold: Optional[str | int | float] = None
    low_stock_unit: Optional[str] = None
    package_count: Optional[str | int | float] = None
    package_size: Optional[str | int | float] = None
    package_unit: Optional[str] = None
    storage: Optional[Literal["fridge", "freezer", "pantry"]] = None
    brand_variant: Optional[str] = None
    is_staple: Optional[bool] = None
    use_soon: Optional[bool] = None
    expiry_date: Optional[str] = None


class BulkConfirmRequest(BaseModel):
    destination: Literal["pantry", "shopping_list"]
    items: list[PantryItemCreate]


class StaplesSyncRequest(BaseModel):
    names: list[str] = Field(default_factory=list)


class PantryMatchRequest(BaseModel):
    names: list[str] = Field(default_factory=list)


class ShoppingItemUpdate(BaseModel):
    checked: Optional[bool] = None
    name: Optional[str] = None
    quantity_label: Optional[str] = None
    purchase_quantity: Optional[str | int | float] = None
    purchase_unit: Optional[str] = None


class StockAmountRequest(BaseModel):
    quantity: str | int | float
    unit: str


class CookLine(BaseModel):
    pantry_item_id: str
    skip: bool = False
    usage_quantity: Optional[str | int | float] = None
    usage_unit: Optional[str] = None
    expected_quantity: Optional[str | int | float] = None
    approximate_status: Optional[Literal["unchanged", "enough", "low", "out"]] = None


class CookConfirmRequest(BaseModel):
    idempotency_key: Optional[str] = None
    cook_event_id: Optional[str] = None
    lines: list[CookLine] = Field(default_factory=list)


class CookUndoRequest(BaseModel):
    event_id: str


class MealIngredient(BaseModel):
    name: str
    quantity: Optional[str] = None
    unit: Optional[str] = None
    role: Optional[str] = "core"


class MealPlanRequest(BaseModel):
    ingredients: list[MealIngredient] = Field(default_factory=list)
    recipe_servings: Optional[int] = None
    servings: Optional[int] = None


class DeficitLine(BaseModel):
    name: str
    role: Optional[str] = None
    selected: Optional[bool] = None
    required_quantity: Optional[str | int | float] = None
    required_unit: Optional[str] = None
    purchase_quantity: Optional[str | int | float] = None
    purchase_unit: Optional[str] = None


class DeficitShoppingRequest(BaseModel):
    recipe_id: str
    servings: int
    occasion_id: Optional[str] = None
    combine: bool = False
    lines: list[DeficitLine] = Field(default_factory=list)


class TransferLine(BaseModel):
    shopping_item_id: str
    name: Optional[str] = None
    tracking_mode: Optional[Literal["exact", "approximate"]] = "approximate"
    quantity: Optional[str | int | float] = None
    unit: Optional[str] = None
    stock_status: Optional[str] = "enough"
    brand_variant: Optional[str] = None
    storage: StorageLocation = "pantry"
    expiry_date: Optional[str] = None
    use_soon: Optional[bool] = False
    target_pantry_item_id: Optional[str] = None


class ShoppingTransferRequest(BaseModel):
    idempotency_key: str
    lines: list[TransferLine]
