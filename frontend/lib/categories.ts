export const CATEGORIES = ["High protein", "Quick dinners", "Indian", "Want to try"] as const;

export type Category = (typeof CATEGORIES)[number];
