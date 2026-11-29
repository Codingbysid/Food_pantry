export const DEFAULT_CATEGORIES = [
  "High protein",
  "Quick dinners",
  "Meal prep",
  "Indian",
  "Indo-Chinese",
  "Breakfast",
  "Snacks",
  "Vegetarian",
  "Comfort food",
  "Desserts",
  "Want to try",
] as const;

export const CATEGORIES = DEFAULT_CATEGORIES;

export type Category = (typeof CATEGORIES)[number];
