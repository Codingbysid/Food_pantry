"use client";

import { useState } from "react";
import { adaptRecipe, confirmGroceries, saveAdaptation } from "@/lib/api";
import { applyDiffEdits, type AdaptationDiff, type ChatMessage, type SavedAdaptation } from "@/lib/adapt";
import { isNonPurchasableItem, type PantryDraft } from "@/lib/pantry";
import { RecipeDiffView } from "./RecipeDiffView";
import { useToast } from "./ToastProvider";

type Props = {
  recipeId: string;
  open: boolean;
  initialRequest?: string;
  onClose: () => void;
  onSaved: (saved: SavedAdaptation) => void;
};

export function AdaptDrawer({ recipeId, open, initialRequest = "", onClose, onSaved }: Props) {
  const [message, setMessage] = useState(initialRequest);
  const [history, setHistory] = useState<ChatMessage[]>([]);
  const [diff, setDiff] = useState<AdaptationDiff | null>(null);
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const { toast } = useToast();

  if (!open) return null;

  async function ask(text: string) {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    setMessage("");
    try {
      const next = await adaptRecipe(recipeId, trimmed, history, diff);
      setDiff(next);
      setPrompt(trimmed);
      setHistory((current) => [
        ...current,
        { role: "user", content: trimmed },
        { role: "assistant", content: `${next.adapted_title}. ${next.impact_summary}` },
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not adapt that recipe.");
    } finally {
      setBusy(false);
    }
  }

  async function save(updated: AdaptationDiff) {
    setSaving(true);
    setError("");
    try {
      const saved = await saveAdaptation(recipeId, applyDiffEdits(updated), prompt || updated.adapted_title);
      onSaved(saved);
      setNotice("Saved as its own version. The original card is unchanged.");
      toast("Adaptation saved.", "success");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not save that version.";
      setError(message);
      toast(message, "error");
    } finally {
      setSaving(false);
    }
  }

  async function addMissing(items: string[]) {
    setError("");
    const purchasable = items.filter((name) => !isNonPurchasableItem(name));
    if (purchasable.length === 0) {
      setNotice("No purchasable items to add.");
      return;
    }
    const drafts: PantryDraft[] = purchasable.map((name) => ({
      name,
      quantity_label: null,
      storage: "pantry",
      brand_variant: null,
      is_staple: false,
      use_soon: false,
      expiry_date: null,
    }));
    try {
      await confirmGroceries("shopping_list", drafts);
      setNotice(`Added ${purchasable.length} item${purchasable.length === 1 ? "" : "s"} to the shopping list.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update the shopping list.");
    }
  }

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-ink/40">
      <div className="flex h-full w-full max-w-lg flex-col bg-paper shadow-xl">
        <div className="flex items-start justify-between gap-3 px-4 pb-2 pt-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-herb">Adapt</p>
            <h2 className="font-serif text-3xl">Change this recipe</h2>
          </div>
          <button type="button" onClick={onClose} className="h-10 px-2 font-semibold">
            Close
          </button>
        </div>
        <div className="flex-1 space-y-4 overflow-y-auto px-4 pb-4">
          <p className="text-sm text-muted">
            Ask for what you have, a diet change, or less time. The original recipe stays as the creator wrote it.
          </p>
          {history.length > 0 ? (
            <ul className="space-y-2">
              {history.map((item, index) => (
                <li
                  key={`${item.role}-${index}`}
                  className={`rounded-2xl px-3 py-2 text-sm ${item.role === "user" ? "bg-herb text-white" : "bg-card ring-1 ring-black/5"}`}
                >
                  {item.content}
                </li>
              ))}
            </ul>
          ) : null}
          {error ? (
            <p role="alert" className="text-sm text-[#9a3412]">
              {error}
            </p>
          ) : null}
          {notice ? <p className="text-sm font-semibold text-herb">{notice}</p> : null}
          {diff ? (
            <RecipeDiffView
              key={`${diff.adapted_title}-${history.length}`}
              diff={diff}
              onSaveAdaptation={save}
              onAddMissingToShopping={addMissing}
              onQuickFollowUp={ask}
              isSaving={saving}
            />
          ) : null}
        </div>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void ask(message);
          }}
          className="border-t border-line bg-paper px-4 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"
        >
          <div className="flex gap-2">
            <input
              value={message}
              onChange={(event) => setMessage(event.target.value)}
              placeholder="No cream, use the fridge, higher protein"
              aria-label="Adaptation request"
              className="h-12 min-w-0 flex-1 rounded-2xl bg-card px-3 ring-1 ring-black/10"
            />
            <button
              type="submit"
              disabled={busy || !message.trim()}
              className="h-12 rounded-2xl bg-herb px-4 font-semibold text-white disabled:opacity-50"
            >
              {busy ? "…" : "Send"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
