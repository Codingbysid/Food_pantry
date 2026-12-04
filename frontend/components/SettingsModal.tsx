"use client";

import { useEffect, useState } from "react";
import { deleteAccount, getProfile, revokeOtherSessions, saveProfile } from "@/lib/api";
import { CATEGORIES } from "@/lib/categories";
import { PROFILE_UPDATED, type UserProfile } from "@/lib/profile";
import { isSupabaseConfigured, supabase } from "@/lib/supabase";
import { useToast } from "./ToastProvider";

type TagField = "allergies" | "dietary_rules" | "custom_categories";

const QUICK_ALLERGIES = ["Peanuts", "Tree nuts", "Dairy", "Eggs", "Gluten", "Soy", "Shellfish"];
const QUICK_DIETARY = ["High protein", "Vegetarian", "Eggetarian", "No beef", "Low carb", "Dairy-free"];
const QUICK_CATEGORIES = [
  "Low carb",
  "Air fryer",
  "One-pot",
  "Vegan",
  "Gluten-free",
  "Late night",
  "Party / hosting",
  "Soups & salads",
];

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
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [userFullName, setUserFullName] = useState<string | null>(null);
  const [signingOut, setSigningOut] = useState(false);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [deleteConfirmText, setDeleteConfirmText] = useState("");
  const [deletePassword, setDeletePassword] = useState("");
  const [deletingAccount, setDeletingAccount] = useState(false);
  const [revokingSessions, setRevokingSessions] = useState(false);
  const { toast } = useToast();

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
    if (isSupabaseConfigured) {
      supabase.auth
        .getSession()
        .then(({ data }) => {
          if (cancelled) return;
          setUserEmail(data.session?.user?.email ?? null);
          const rawName = data.session?.user?.user_metadata?.full_name;
          setUserFullName(typeof rawName === "string" && rawName.trim() ? rawName.trim() : null);
        })
        .catch(() => undefined);
    }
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
      toast("Kitchen settings saved.", "success");
      onSaved?.(saved);
      window.dispatchEvent(new Event(PROFILE_UPDATED));
      window.setTimeout(onClose, 400);
    } catch {
      setStatus("Could not save settings. Check that the API is running.");
      toast("Could not save settings.", "error");
    } finally {
      setSaving(false);
    }
  }

  function clearLocalAuthKeys() {
    try {
      localStorage.removeItem("pantry_user_id");
      localStorage.removeItem("user_id");
    } catch {
      // Ignore storage errors.
    }
  }

  async function handleSignOut() {
    setSigningOut(true);
    setStatus("");
    try {
      if (isSupabaseConfigured) {
        await supabase.auth.signOut();
      }
      clearLocalAuthKeys();
      onClose();
    } catch {
      setStatus("Could not sign out. Try again.");
    } finally {
      setSigningOut(false);
    }
  }

  async function handleRevokeSessions() {
    setRevokingSessions(true);
    setStatus("");
    try {
      await revokeOtherSessions();
      if (isSupabaseConfigured) {
        await supabase.auth.signOut({ scope: "global" }).catch(() => undefined);
      }
      clearLocalAuthKeys();
      onClose();
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Could not sign out other devices.");
    } finally {
      setRevokingSessions(false);
    }
  }

  async function handleDeleteAccount() {
    if (deleteConfirmText.trim() !== "DELETE" || !deletePassword) return;
    setDeletingAccount(true);
    setStatus("");
    try {
      await deleteAccount(deletePassword);
      if (isSupabaseConfigured) {
        await supabase.auth.signOut().catch(() => undefined);
      }
      clearLocalAuthKeys();
      onClose();
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Could not delete account.");
    } finally {
      setDeletingAccount(false);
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
              placeholder="Add a category, such as Air fryer"
              suggestions={QUICK_CATEGORIES}
              onInput={setCategoryInput}
              onAdd={() => {
                addTag("custom_categories", categoryInput);
                setCategoryInput("");
              }}
              onRemove={(value) => removeTag("custom_categories", value)}
              onSuggest={(value) => addTag("custom_categories", value)}
            />

            <section className="space-y-3 border-t border-line pt-5">
              <h3 className="text-sm font-semibold uppercase tracking-wider text-muted">Account</h3>
              {userFullName || userEmail ? (
                <div className="text-sm text-ink">
                  {userFullName ? <p className="font-semibold text-base">{userFullName}</p> : null}
                  {userEmail ? (
                    <p className={userFullName ? "text-muted" : ""}>
                      {userFullName ? userEmail : <>Signed in as <span className="font-semibold">{userEmail}</span></>}
                    </p>
                  ) : null}
                </div>
              ) : null}
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={handleSignOut}
                  disabled={signingOut || deletingAccount || revokingSessions}
                  className="h-11 rounded-2xl bg-paper px-4 text-sm font-semibold text-ink ring-1 ring-black/10 disabled:opacity-50"
                >
                  {signingOut ? "Signing out…" : "Sign Out"}
                </button>
                <button
                  type="button"
                  onClick={handleRevokeSessions}
                  disabled={signingOut || deletingAccount || revokingSessions}
                  className="h-11 rounded-2xl bg-paper px-4 text-sm font-semibold text-ink ring-1 ring-black/10 disabled:opacity-50"
                >
                  {revokingSessions ? "Signing out…" : "Sign out all devices"}
                </button>
                {!confirmDeleteOpen ? (
                  <button
                    type="button"
                    onClick={() => {
                      setConfirmDeleteOpen(true);
                      setDeleteConfirmText("");
                    }}
                    disabled={signingOut || deletingAccount || revokingSessions}
                    className="h-11 rounded-2xl bg-[#fde8e2] px-4 text-sm font-semibold text-[#9a3412] disabled:opacity-50"
                  >
                    Delete Account
                  </button>
                ) : null}
              </div>

              {confirmDeleteOpen ? (
                <div className="space-y-2.5 rounded-2xl bg-[#fde8e2]/60 p-3.5 ring-1 ring-[#9a3412]/20">
                  <p className="text-sm font-semibold text-[#9a3412]">
                    This permanently deletes your account, recipes, pantry, shopping list, and settings.
                  </p>
                  <label htmlFor="delete-account-confirm" className="block text-xs font-semibold text-[#9a3412]">
                    Type DELETE to confirm
                  </label>
                  <input
                    id="delete-account-confirm"
                    type="text"
                    value={deleteConfirmText}
                    onChange={(e) => setDeleteConfirmText(e.target.value)}
                    placeholder="DELETE"
                    autoCapitalize="characters"
                    autoComplete="off"
                    className="h-11 w-full rounded-xl bg-card px-3 text-sm ring-1 ring-[#9a3412]/30 outline-none"
                  />
                  <label htmlFor="delete-account-password" className="block text-xs font-semibold text-[#9a3412]">
                    Current password
                  </label>
                  <input
                    id="delete-account-password"
                    type="password"
                    value={deletePassword}
                    onChange={(e) => setDeletePassword(e.target.value)}
                    autoComplete="current-password"
                    className="h-11 w-full rounded-xl bg-card px-3 text-sm ring-1 ring-[#9a3412]/30 outline-none"
                  />
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        setConfirmDeleteOpen(false);
                        setDeleteConfirmText("");
                      }}
                      disabled={deletingAccount}
                      className="h-10 rounded-xl bg-card px-3 text-sm font-semibold ring-1 ring-black/10"
                    >
                      Cancel
                    </button>
                    <button
                      type="button"
                      onClick={handleDeleteAccount}
                      disabled={deletingAccount || deleteConfirmText.trim() !== "DELETE" || !deletePassword}
                      className="h-10 rounded-xl bg-[#9a3412] px-4 text-sm font-semibold text-white disabled:opacity-40"
                    >
                      {deletingAccount ? "Deleting…" : "Confirm permanent deletion"}
                    </button>
                  </div>
                </div>
              ) : null}
            </section>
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
