export type UserProfile = {
  id?: string;
  dietary_rules: string[];
  allergies: string[];
  custom_categories: string[];
};

export const PROFILE_UPDATED = "profile-updated";
