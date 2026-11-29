"use client";

import { useCallback, useEffect, useState } from "react";
import { getProfile } from "./api";
import { DEFAULT_CATEGORIES } from "./categories";
import { PROFILE_UPDATED, type UserProfile } from "./profile";

const FALLBACK_CATEGORIES = [...DEFAULT_CATEGORIES];

export function useUserProfile() {
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshProfile = useCallback(async () => {
    try {
      const next = await getProfile();
      setProfile({
        id: next.id,
        dietary_rules: next.dietary_rules ?? [],
        allergies: next.allergies ?? [],
        custom_categories: next.custom_categories?.length ? next.custom_categories : FALLBACK_CATEGORIES,
      });
    } catch {
      setProfile(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    const load = () => {
      getProfile()
        .then((next) => {
          if (cancelled) return;
          setProfile({
            id: next.id,
            dietary_rules: next.dietary_rules ?? [],
            allergies: next.allergies ?? [],
            custom_categories: next.custom_categories?.length ? next.custom_categories : FALLBACK_CATEGORIES,
          });
        })
        .catch(() => {
          if (!cancelled) setProfile(null);
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    };
    load();
    window.addEventListener(PROFILE_UPDATED, load);
    return () => {
      cancelled = true;
      window.removeEventListener(PROFILE_UPDATED, load);
    };
  }, []);

  return {
    customCategories: profile?.custom_categories?.length ? profile.custom_categories : FALLBACK_CATEGORIES,
    dietaryRules: profile?.dietary_rules ?? [],
    allergies: profile?.allergies ?? [],
    loading,
    refreshProfile,
  };
}
