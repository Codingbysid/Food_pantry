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
  state: "enough" | "short" | "missing" | "check" | "unit_mismatch" | "unknown_quantity" | "unspecified_quantity";
  detail: string;
  display_quantity?: string | null;
  required_quantity: string | null;
  required_unit: string | null;
  pantry_item_id: string | null;
  available_quantity: string | null;
  available_unit: string | null;
  shortfall_quantity: string | null;
  shortfall_unit: string | null;
  shortfall_amount?: string | null;
  spice_estimate?: { grams: string; unit: string; label: string } | null;
  tracking_mode: TrackingMode | null;
  stock_status: StockStatus | null;
  scaled: boolean;
  unit_mismatch?: boolean;
  unknown_quantity?: boolean;
  unspecified_quantity?: boolean;
  warnings?: string[];
  current_stock?: string;
  projected_quantity?: string | null;
  projected_unit?: string | null;
  projected_stock?: string;
  proposed_usage?: string | null;
  proposed_unit?: string | null;
  approximate_status?: "unchanged" | "enough" | "low" | "out";
  non_purchasable?: boolean;
  is_optional?: boolean;
  default_selected_for_shopping?: boolean;
  swap_with?: string | null;
  swap_pantry_item_id?: string | null;
};

export type MealPlanResult = {
  servings: number | null;
  recipe_servings: number | null;
  ready: boolean;
  state: "ready" | "check_quantities";
  unscaled: string[];
  lines: PlanMealLine[];
};

const NON_PURCHASABLE_SET = new Set([
  "water",
  "tap water",
  "warm water",
  "hot water",
  "cold water",
  "boiling water",
  "lukewarm water",
  "ice water",
  "filtered water",
  "drinking water",
  "salted water",
  "room temperature water",
  "pasta water",
  "reserved pasta water",
  "pasta cooking water",
  "starchy pasta water",
  "noodle water",
  "reserved noodle water",
  "noodle cooking water",
  "cooking water",
  "boiling pasta water",
  "steaming water",
  "soaking water",
  "ice",
  "ice cube",
  "ice cubes",
  "crushed ice",
]);

export function isNonPurchasableItem(name: string): boolean {
  const cleaned = (name || "")
    .toLowerCase()
    .replace(/\([^)]*\)/g, " ")
    .split(",")[0]
    .replace(/^\d+[\d./]*\s*/, "")
    .replace(/\s+/g, " ")
    .trim();
  if (!cleaned) return false;
  if (NON_PURCHASABLE_SET.has(cleaned)) return true;
  return /^(?:reserved\s+)?(?:pasta|noodle|cooking|boiling|tap|warm|hot|cold|ice|salted|starchy)\s+water$/.test(
    cleaned,
  );
}

export function isOptionalRecipeItem(name: string, role?: string | null): boolean {
  const r = (role || "").trim().toLowerCase();
  if (r === "garnish" || r === "optional") return true;
  return /\b(?:optional|for garnish|to garnish|for serving|to serve)\b/i.test(name || "");
}

export const STORAGE_OPTIONS: StoragePlace[] = ["fridge", "freezer", "pantry"];

