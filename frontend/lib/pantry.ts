export type StoragePlace = "fridge" | "freezer" | "pantry";
export type GroceryDestination = "pantry" | "shopping_list";
export type StockStatus = "enough" | "low" | "out" | "unknown";
export type TrackingMode = "exact" | "approximate";

export type ParsedGroceryItem = {
  name: string;
  quantity_label: string | null;
  quantity?: string | number | null;
  unit?: string | null;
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
  tracking_mode?: TrackingMode;
  quantity?: string | number | null;
  unit?: string | null;
  stock_status?: StockStatus;
  low_stock_threshold?: string | number | null;
  low_stock_unit?: string | null;
  package_count?: string | number | null;
  package_size?: string | number | null;
  package_unit?: string | null;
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
  version?: number;
};

export type ShoppingItem = {
  id: string;
  name: string;
  quantity_label: string | null;
  tracking_mode?: TrackingMode;
  quantity?: string | number | null;
  unit?: string | null;
  required_quantity?: string | number | null;
  required_unit?: string | null;
  purchase_quantity?: string | number | null;
  purchase_unit?: string | null;
  brand_variant?: string | null;
  storage?: StoragePlace | null;
  source_recipe_id: string | null;
  checked: boolean;
  created_at: string;
};

export type PlanMealLine = {
  ingredient: string;
  role: string;
  state: "enough" | "short" | "missing" | "check" | "unit_mismatch" | "unknown_quantity";
  detail: string;
  required_quantity: string | null;
  required_unit: string | null;
  pantry_item_id: string | null;
  available_quantity: string | null;
  available_unit: string | null;
  shortfall_quantity: string | null;
  shortfall_unit: string | null;
  tracking_mode: TrackingMode | null;
  stock_status: StockStatus | null;
  scaled: boolean;
  unit_mismatch?: boolean;
  unknown_quantity?: boolean;
  warnings?: string[];
  current_stock?: string;
  projected_quantity?: string | null;
  projected_unit?: string | null;
  projected_stock?: string;
  proposed_usage?: string | null;
  proposed_unit?: string | null;
  approximate_status?: "unchanged" | "enough" | "low" | "out";
};

export type MealPlanResult = {
  servings: number | null;
  recipe_servings: number | null;
  ready: boolean;
  state: "ready" | "check_quantities";
  unscaled: string[];
  lines: PlanMealLine[];
};

export const STORAGE_OPTIONS: StoragePlace[] = ["fridge", "freezer", "pantry"];

