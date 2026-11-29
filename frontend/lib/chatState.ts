import type { AdaptationDiff, ChatMessage, ChatMode, UnifiedChatResponse } from "./adapt";
import type { SavedRecipe } from "./types";

export type ThreadEntry =
  | { id: string; kind: "user"; content: string }
  | { id: string; kind: "assistant"; payload: UnifiedChatResponse; prompt: string };

export type ChatModeState = {
  mode: ChatMode;
  input: string;
  error: string;
  recipeId: string;
  currentAdaptation: AdaptationDiff | null;
  thread: ThreadEntry[];
  chatHistory: ChatMessage[];
};

export function createInitialModeState(nextMode: ChatMode, savedRecipes: SavedRecipe[]): ChatModeState {
  return {
    mode: nextMode,
    input: "",
    error: "",
    recipeId: nextMode === "adapt_saved" && savedRecipes.length === 1 ? savedRecipes[0].id : "",
    currentAdaptation: null,
    thread: [],
    chatHistory: [],
  };
}
