export type RecipeTimeLike = {
  prep_time_minutes?: number | null;
  cook_time_minutes?: number | null;
  total_time_minutes?: number | null;
};

export function formatRecipeTime(item?: RecipeTimeLike | null): string | null {
  if (!item) return null;
  const prep = typeof item.prep_time_minutes === "number" && item.prep_time_minutes > 0 ? item.prep_time_minutes : 0;
  const cook = typeof item.cook_time_minutes === "number" && item.cook_time_minutes > 0 ? item.cook_time_minutes : 0;
  const total =
    typeof item.total_time_minutes === "number" && item.total_time_minutes > 0
      ? item.total_time_minutes
      : prep + cook;

  if (prep > 0 && cook > 0) {
    return `Prep ${prep}m · Cook ${cook}m · Total ${total}m`;
  }
  if (cook > 0) {
    return `Cook ${cook}m · Total ${total}m`;
  }
  if (prep > 0) {
    return total > prep ? `Prep ${prep}m · Total ${total}m` : `Prep ${prep}m`;
  }
  if (total > 0) {
    return `Total ${total}m`;
  }
  return null;
}
