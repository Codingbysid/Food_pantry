"use client";

import { useEffect, useState } from "react";
import { getProfile, saveProfile } from "@/lib/api";
import { CATEGORIES } from "@/lib/categories";
import { PROFILE_UPDATED, type UserProfile } from "@/lib/profile";

type TagField = "allergies" | "dietary_rules" | "custom_categories";

const QUICK_ALLERGIES = ["Peanuts", "Tree nuts", "Dairy", "Eggs", "Gluten", "Soy", "Shellfish"];
const QUICK_DIETARY = ["High protein", "Vegetarian", "Eggetarian", "No beef", "Low carb", "Dairy-free"];

const EMPTY: UserProfile = {
  dietary_rules: [],
  allergies: [],
  custom_categories: [...CATEGORIES],
};

export function SettingsModal({
  isOpen,
  onClose,
  onSaved,
}: {
  isOpen: boolean;
  onClose: () => void;
  onSaved?: (profile: UserProfile) => void;
}) {
  const [profile, setProfile] = useState<UserProfile>(EMPTY);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState("");
  const [allergyInput, setAllergyInput] = useState("");
  const [dietInput, setDietInput] = useState("");
  const [categoryInput, setCategoryInput] = useState("");

  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    getProfile()
      .then((data) => {
        if (cancelled) return;
        setProfile({
          id: data.id,
          dietary_rules: data.dietary_rules ?? [],
          allergies: data.allergies ?? [],
          custom_categories: data.custom_categories?.length ? data.custom_categories : [...CATEGORIES],
        });
      })
      .catch(() => {
        if (!cancelled) setStatus("Could not load settings.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen]);

  if (!isOpen) return null;

  function addTag(field: TagField, rawValue: string) {
    const value = rawValue.trim();
    if (!value) return;
    setProfile((current) => {
      const exists = current[field].some((item) => item.toLowerCase() === value.toLowerCase());
      if (exists) return current;
      return { ...current, [field]: [...current[field], value] };
    });
  }

  function removeTag(field: TagField, value: string) {
    setProfile((current) => ({
      ...current,
      [field]: current[field].filter((item) => item !== value),
    }));
  }

  async function handleSave() {
    setSaving(true);
    setStatus("");
    try {
      const saved = await saveProfile({
        dietary_rules: profile.dietary_rules,
        allergies: profile.allergies,
        custom_categories: profile.custom_categories,
      });
      setProfile(saved);
      setStatus("Saved.");
      onSaved?.(saved);
      window.dispatchEvent(new Event(PROFILE_UPDATED));
      window.setTimeout(onClose, 400);
    } catch {
      setStatus("Could not save settings. Check that the API is running.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 sm:items-center sm:p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="kitchen-settings-title"
        className="flex max-h-[min(90dvh,100dvh)] w-full max-w-lg flex-col overflow-hidden rounded-t-3xl bg-card shadow-xl sm:rounded-3xl"
      >
        <div className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-5 pb-3 pt-5">
          <div>
            <h2 id="kitchen-settings-title" className="font-serif text-3xl">
              Kitchen settings
            </h2>
            <p className="mt-1 text-sm text-muted">Used when a Reel is tagged and when a recipe is adapted.</p>
          </div>
          <button type="button" onClick={onClose} aria-label="Close settings" className="h-10 rounded-full px-3 text-muted">
            Close
          </button>
        </div>

        {loading ? (
          <p className="px-5 py-8 text-center text-muted">Loading your kitchen…</p>
        ) : (
          <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-4">
            <TagSection
              title="Allergies"
              hint="Adaptation will avoid these and flag labels that still need a check."
              tone="alert"
              values={profile.allergies}
              input={allergyInput}
              placeholder="Add an allergy, such as sesame"
              suggestions={QUICK_ALLERGIES}
              onInput={setAllergyInput}
              onAdd={() => {
                addTag("allergies", allergyInput);
                setAllergyInput("");
              }}
              onRemove={(value) => removeTag("allergies", value)}
              onSuggest={(value) => addTag("allergies", value)}
            />
            <TagSection
              title="Dietary rules"
              tone="herb"
              values={profile.dietary_rules}
              input={dietInput}
              placeholder="Add a rule, such as less oil"
              suggestions={QUICK_DIETARY}
              onInput={setDietInput}
              onAdd={() => {
                addTag("dietary_rules", dietInput);
                setDietInput("");
              }}
              onRemove={(value) => removeTag("dietary_rules", value)}
              onSuggest={(value) => addTag("dietary_rules", value)}
            />
            <TagSection
              title="Recipe categories"
              hint="New Reels are tagged from this list."
              tone="neutral"
              values={profile.custom_categories}
              input={categoryInput}
              placeholder="Add a category, such as meal prep"
              suggestions={[]}
              onInput={setCategoryInput}
              onAdd={() => {
                addTag("custom_categories", categoryInput);
                setCategoryInput("");
              }}
              onRemove={(value) => removeTag("custom_categories", value)}
              onSuggest={() => undefined}
            />
          </div>
        )}

        <div className="flex shrink-0 items-center justify-between gap-3 border-t border-line px-5 py-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
          <p className="text-sm text-muted">{status}</p>
          <div className="flex gap-2">
            <button type="button" onClick={onClose} className="h-11 rounded-2xl bg-paper px-4 text-sm font-semibold ring-1 ring-black/10">
              Cancel
            </button>
            <button
              type="button"
              onClick={handleSave}
              disabled={saving || loading}
              className="h-11 rounded-2xl bg-herb px-4 text-sm font-semibold text-white disabled:opacity-50"
            >
              {saving ? "Saving…" : "Save settings"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function TagSection({
  title,
  hint,
  tone,
  values,
  input,
  placeholder,
  suggestions,
  onInput,
  onAdd,
  onRemove,
  onSuggest,
}: {
  title: string;
  hint?: string;
  tone: "alert" | "herb" | "neutral";
  values: string[];
  input: string;
  placeholder: string;
  suggestions: string[];
  onInput: (value: string) => void;
  onAdd: () => void;
  onRemove: (value: string) => void;
  onSuggest: (value: string) => void;
}) {
  const chip =
    tone === "alert"
      ? "bg-[#fde8e2] text-[#9a3412]"
      : tone === "herb"
        ? "bg-[#e7f3ef] text-herb"
        : "bg-[#efeae2] text-ink";
  const remaining = suggestions.filter((item) => !values.some((value) => value.toLowerCase() === item.toLowerCase()));

  return (
    <section className="space-y-2">
      <h3 className="text-sm font-semibold uppercase tracking-wider text-muted">{title}</h3>
      {hint ? <p className="text-sm text-muted">{hint}</p> : null}
      <div className="flex flex-wrap gap-1.5">
        {values.map((item) => (
          <span key={item} className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-sm font-semibold ${chip}`}>
            {item}
            <button type="button" onClick={() => onRemove(item)} aria-label={`Remove ${item}`} className="px-1">
              ×
            </button>
          </span>
        ))}
      </div>
      <div className="flex gap-2">
        <input
          type="text"
          value={input}
          onChange={(event) => onInput(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              onAdd();
            }
          }}
          placeholder={placeholder}
          aria-label={title}
          className="h-11 min-w-0 flex-1 rounded-2xl bg-paper px-3 ring-1 ring-black/10"
        />
        <button type="button" onClick={onAdd} className="h-11 rounded-2xl bg-paper px-3 text-sm font-semibold ring-1 ring-black/10">
          Add
        </button>
      </div>
      {remaining.length > 0 ? (
        <div className="flex flex-wrap gap-1.5">
          {remaining.map((item) => (
            <button
              key={item}
              type="button"
              onClick={() => onSuggest(item)}
              className="rounded-full border border-dashed border-[#d9d0c3] px-3 py-1 text-sm text-muted"
            >
              + {item}
            </button>
          ))}
        </div>
      ) : null}
    </section>
  );
}
