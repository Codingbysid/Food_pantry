export type StoragePlace = "fridge" | "freezer" | "pantry";
export type GroceryDestination = "pantry" | "shopping_list";

export type ParsedGroceryItem = {
  name: string;
  quantity_label: string | null;
  storage: StoragePlace;
  brand_variant: string | null;
  use_soon: boolean;
};

export type ParsedGroceryResponse = {
  suggested_destination: GroceryDestination;
  items: ParsedGroceryItem[];
};

export type PantryDraft = {
  name: string;
  quantity_label: string | null;
  storage: StoragePlace;
  brand_variant: string | null;
  is_staple: boolean;
  use_soon: boolean;
  expiry_date: string | null;
};

export type PantryItem = PantryDraft & {
  id: string;
  created_at: string;
  updated_at: string;
};

export type ShoppingItem = {
  id: string;
  name: string;
  quantity_label: string | null;
  source_recipe_id: string | null;
  checked: boolean;
  created_at: string;
};

export const STORAGE_OPTIONS: StoragePlace[] = ["fridge", "freezer", "pantry"];
