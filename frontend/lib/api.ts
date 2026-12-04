import type {
  AdaptationDiff,
  ChatMessage,
  ChatMode,
  SavedAdaptation,
  TonightBuckets,
  UnifiedChatResponse,
} from "./adapt";
import { CATEGORIES } from "./categories";
import type { UserProfile } from "./profile";
import type {
  GroceryDestination,
  PantryDraft,
  PantryItem,
  ParsedGroceryResponse,
  ShoppingItem,
  StoragePlace,
} from "./pantry";
import type { IngestResponse, RecipeDraft, SavedRecipe } from "./types";
import { isSupabaseConfigured, supabase } from "./supabase";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

function apiUrl(path: string) {
  return `${API_URL}${path}`;
}

function getDevUserId(): string | null {
  if (typeof window === "undefined" || process.env.NODE_ENV === "production") return null;
  try {
    return localStorage.getItem("pantry_user_id") || localStorage.getItem("user_id");
  } catch {
    return null;
  }
}

async function parseErrorResponse(response: Response, path: string): Promise<string> {
  const headerRequestId = response.headers.get("X-Request-Id");
  let detailMessage = "";
  let bodyRequestId: string | null = null;

  try {
    const body = await response.json();
    if (typeof body?.request_id === "string" && body.request_id.trim()) {
      bodyRequestId = body.request_id.trim();
    }
    if (typeof body?.detail === "string") {
      detailMessage = body.detail;
    } else if (Array.isArray(body?.detail)) {
      detailMessage = body.detail
        .map((item: { msg?: string }) => item.msg)
        .filter(Boolean)
        .join(" ");
    } else if (typeof body?.message === "string") {
      detailMessage = body.message;
    }
  } catch {
    // Response body was not JSON.
  }

  const requestId = bodyRequestId || headerRequestId || null;
  const baseMessage = detailMessage || `Request failed (${response.status}).`;

  if (requestId) {
    console.error(`[apiFetch] status=${response.status} path=${path} request_id=${requestId}`);
  } else {
    console.error(`[apiFetch] status=${response.status} path=${path}`);
  }

  if (response.status >= 500 && requestId) {
    return `${baseMessage} (Ref: ${requestId.slice(0, 8)})`;
  }
  return baseMessage;
}

export async function apiFetch<T>(path: string, options?: RequestInit): Promise<T> {
  const headers = new Headers(options?.headers);

  if (!(options?.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  if (typeof window !== "undefined" && isSupabaseConfigured && !headers.has("Authorization")) {
    try {
      const {
        data: { session },
      } = await supabase.auth.getSession();
      if (session?.access_token) {
        headers.set("Authorization", `Bearer ${session.access_token}`);
      }
    } catch {
      // Ignore session lookup errors; unauthenticated calls will receive 401 if protected.
    }
  }

  if (!headers.has("Authorization")) {
    const devUserId = getDevUserId();
    if (devUserId && !headers.has("X-User-Id")) {
      headers.set("X-User-Id", devUserId);
    }
  }

  const init: RequestInit = {
    ...options,
    headers,
  };

  let response: Response;
  try {
    response = await fetch(apiUrl(path), init);
  } catch {
    throw new Error("Unable to reach the server. Please check your internet connection or try again.");
  }
  if (response.status === 401 && typeof window !== "undefined" && isSupabaseConfigured) {
    await supabase.auth.signOut().catch(() => undefined);
  }
  if (!response.ok) throw new Error(await parseErrorResponse(response, path));
  return response.json() as Promise<T>;
}

export const request = apiFetch;

export function deleteAccount(password: string) {
  return apiFetch<{ deleted: string }>("/api/account", {
    method: "DELETE",
    body: JSON.stringify({ confirmation: "DELETE", password }),
  });
}

export function revokeOtherSessions() {
  return apiFetch<{ revoked: boolean; detail: string }>("/api/account/sessions/revoke", { method: "POST" });
}

const inflightIngest = new Map<string, Promise<IngestResponse>>();

export function ingestUrl(url: string, categories: string[] = [...CATEGORIES]) {
  const key = `${url}::${categories.join("|")}`;
  const existing = inflightIngest.get(key);
  if (existing) return existing;

  const pending = request<IngestResponse>("/api/recipes/ingest-url", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, user_categories: categories }),
  }).finally(() => {
    inflightIngest.delete(key);
  });

  inflightIngest.set(key, pending);
  return pending;
}

export function ingestFallback(caption: string, images: File[], categories: string[] = [...CATEGORIES]) {
  const form = new FormData();
  form.set("caption", caption);
  form.set("user_categories", categories.join(","));
  images.forEach((image) => form.append("images", image));
  return request<IngestResponse>("/api/recipes/ingest-fallback", {
    method: "POST",
    body: form,
  });
}

export function listRecipes(tag?: string) {
  const path = tag ? `/api/recipes?tag=${encodeURIComponent(tag)}` : "/api/recipes";
  return request<SavedRecipe[]>(path);
}

export function getRecipe(id: string) {
  return request<SavedRecipe>(`/api/recipes/${id}`);
}

export function saveRecipe(recipe: RecipeDraft) {
  return request<SavedRecipe>("/api/recipes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(recipe),
  });
}

export function updateRecipe(id: string, recipe: RecipeDraft) {
  return request<SavedRecipe>(`/api/recipes/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(recipe),
  });
}

export function deleteRecipe(id: string) {
  return request<{ deleted: string }>(`/api/recipes/${id}`, { method: "DELETE" });
}

export function parseGroceries(text: string, image?: File | null) {
  const form = new FormData();
  form.set("text_input", text);
  if (image) form.append("image", image);
  return request<ParsedGroceryResponse>("/api/pantry/parse", { method: "POST", body: form });
}

export function confirmGroceries(destination: GroceryDestination, items: PantryDraft[]) {
  return request<{ destination: GroceryDestination; items: PantryItem[] | ShoppingItem[] }>(
    "/api/pantry/confirm",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ destination, items }),
    },
  );
}

export function listPantry(filter?: { storage?: StoragePlace; useSoon?: boolean }) {
  const params = new URLSearchParams();
  if (filter?.storage) params.set("storage", filter.storage);
  if (filter?.useSoon) params.set("use_soon", "true");
  const query = params.toString();
  return request<PantryItem[]>(query ? `/api/pantry?${query}` : "/api/pantry");
}

export function updatePantryItem(id: string, changes: Partial<PantryDraft>) {
  return request<PantryItem>(`/api/pantry/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(changes),
  });
}

export function deletePantryItem(id: string) {
  return request<{ deleted: string }>(`/api/pantry/${id}`, { method: "DELETE" });
}

export function syncStaples(names: string[]) {
  return request<{ items: PantryItem[] }>("/api/pantry/staples/sync", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ names }),
  });
}

export function listShopping() {
  return request<ShoppingItem[]>("/api/shopping-list");
}

export function updateShoppingItem(id: string, changes: { checked?: boolean }) {
  return request<ShoppingItem>(`/api/shopping-list/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(changes),
  });
}

export function addShoppingItem(
  name: string,
  quantity?: string | number | null,
  unit?: string | null,
  storage?: StoragePlace | null,
  brandVariant?: string | null,
) {
  return request<ShoppingItem>("/api/shopping-list", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name,
      quantity,
      unit,
      storage,
      brand_variant: brandVariant,
    }),
  });
}

export function deleteShoppingItem(id: string) {
  return request<{ deleted: string }>(`/api/shopping-list/${id}`, { method: "DELETE" });
}

export function moveCheckedToPantry(itemIds: string[], storage: StoragePlace) {
  return request<{
    moved_count: number;
    inserted_count: number;
    updated_count: number;
    storage: StoragePlace;
    moved_item_ids: string[];
    pantry_items: PantryItem[];
  }>("/api/shopping-list/move-to-pantry", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ item_ids: itemIds, storage }),
  });
}

export function adaptRecipe(
  id: string,
  userMessage: string,
  chatHistory: ChatMessage[],
  currentAdaptation?: AdaptationDiff | null,
) {
  return request<AdaptationDiff>(`/api/recipes/${id}/adapt`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      user_message: userMessage,
      chat_history: chatHistory,
      current_adaptation: currentAdaptation ?? null,
    }),
  });
}

export function sendChatMessage(params: {
  message: string;
  mode?: ChatMode;
  recipeId?: string | null;
  chatHistory?: ChatMessage[];
  currentAdaptation?: AdaptationDiff | null;
}) {
  return request<UnifiedChatResponse>("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      message: params.message,
      mode: params.mode ?? null,
      recipe_id: params.recipeId || null,
      chat_history: params.chatHistory ?? [],
      current_adaptation: params.currentAdaptation ?? null,
    }),
  });
}

export function matchPantryIngredients(names: string[]) {
  return request<PantryItem[]>("/api/pantry/match", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ names }),
  });
}

export function listAdaptations(id: string) {
  return request<SavedAdaptation[]>(`/api/recipes/${id}/adaptations`);
}

export function saveAdaptation(id: string, diff: AdaptationDiff, promptContext: string) {
  return request<SavedAdaptation>(`/api/recipes/${id}/adaptations`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...diff, prompt_context: promptContext }),
  });
}

export function postCookUpdate(updates: { pantry_item_id: string; new_status: "low" | "out" | "enough" }[]) {
  return request<{ updated: PantryItem[]; removed: string[]; missing: string[] }>("/api/pantry/post-cook-update", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ updates }),
  });
}

export function getProfile() {
  return request<UserProfile>("/api/profile");
}

export function saveProfile(profile: Pick<UserProfile, "dietary_rules" | "allergies" | "custom_categories">) {
  return request<UserProfile>("/api/profile", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(profile),
  });
}

export function tonightRecommendations(tag = "All") {
  const params = new URLSearchParams({ tag });
  return request<{ tag: string; pantry_count: number; buckets: TonightBuckets }>(
    `/api/recommendations/tonight?${params.toString()}`,
  );
}

export function addStock(itemId: string, quantity: string | number, unit: string) {
  return request<PantryItem>(`/api/pantry/${itemId}/add-stock`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ quantity, unit }),
  });
}

export function setRemainingStock(itemId: string, quantity: string | number, unit: string) {
  return request<PantryItem>(`/api/pantry/${itemId}/set-remaining`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ quantity, unit }),
  });
}

export function markPantryItemOut(itemId: string) {
  return request<PantryItem>(`/api/pantry/${itemId}/mark-out`, {
    method: "POST",
  });
}

export function cookPreview(ingredients: { name: string; quantity?: string | null; unit?: string | null; role?: string }[], recipeServings?: number | null, chosenServings?: number | null) {
  return request<import("./pantry").MealPlanResult>("/api/pantry/cook/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ingredients,
      recipe_servings: recipeServings,
      servings: chosenServings,
    }),
  });
}

export function quantityCheck(ingredients: { name: string; quantity?: string | null; unit?: string | null; role?: string }[], recipeServings?: number | null, chosenServings?: number | null) {
  return request<import("./pantry").MealPlanResult>("/api/pantry/quantity-check", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ingredients,
      recipe_servings: recipeServings,
      servings: chosenServings,
    }),
  });
}

export function cookConfirm(
  cookEventId: string,
  lines: {
    pantry_item_id: string;
    skip?: boolean;
    usage_quantity?: string | number | null;
    usage_unit?: string | null;
    expected_quantity?: string | number | null;
    approximate_status?: "unchanged" | "enough" | "low" | "out" | null;
  }[],
) {
  return request<{ status: string; event_id: string; cook_event_id?: string; items: PantryItem[] }>(
    "/api/pantry/cook/confirm",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        cook_event_id: cookEventId,
        idempotency_key: cookEventId,
        lines,
      }),
    },
  );
}

export function undoCookEvent(cookEventId: string) {
  return request<{ status: string; event_id: string; cook_event_id?: string; items?: PantryItem[] }>(
    `/api/inventory/cook-events/${encodeURIComponent(cookEventId)}/undo`,
    {
      method: "POST",
    },
  );
}

export function cookUndo(eventId: string) {
  return undoCookEvent(eventId);
}

export function addDeficitsToShopping(recipeId: string, servings: number, lines: {
  name: string;
  role?: string | null;
  selected?: boolean;
  required_quantity?: string | number | null;
  required_unit?: string | null;
  purchase_quantity?: string | number | null;
  purchase_unit?: string | null;
}[], combine = false, occasionId?: string | null) {
  return request<{ items: ShoppingItem[] }>("/api/shopping-list/from-deficits", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      recipe_id: recipeId,
      servings,
      lines,
      combine,
      occasion_id: occasionId,
    }),
  });
}

export function transferShoppingToPantry(idempotencyKey: string, lines: {
  shopping_item_id: string;
  name?: string;
  tracking_mode?: "exact" | "approximate";
  quantity?: string | number | null;
  unit?: string | null;
  stock_status?: string;
  brand_variant?: string | null;
  storage: StoragePlace;
  expiry_date?: string | null;
  use_soon?: boolean;
  target_pantry_item_id?: string | null;
}[]) {
  return request<{
    status: string;
    event_id: string;
    moved_item_ids: string[];
    inserted_count: number;
    updated_count: number;
    conflicts: { pantry_item_id?: string; reason?: string }[];
    items: PantryItem[];
  }>("/api/shopping-list/transfer", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ idempotency_key: idempotencyKey, lines }),
  });
}

