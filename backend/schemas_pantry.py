from typing import Literal, Optional

from pydantic import BaseModel, Field


class ParsedGroceryItem(BaseModel):
    name: str = Field(..., description="Normalized ingredient name, e.g., 'Greek yogurt', 'red onions'")
    quantity_label: Optional[str] = Field(
        "enough", description="Exact amount if visible (e.g., '500g', '6 eggs'), otherwise 'enough' or 'low'"
    )
    storage: Literal["fridge", "freezer", "pantry"] = Field(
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
    storage: Literal["fridge", "freezer", "pantry"] = "pantry"
    brand_variant: Optional[str] = None
    is_staple: bool = False
    use_soon: bool = False
    expiry_date: Optional[str] = None  # YYYY-MM-DD


class PantryItemUpdate(BaseModel):
    name: Optional[str] = None
    quantity_label: Optional[str] = None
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
