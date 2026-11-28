import type { IngredientRole } from "./types";

export const ROLE_META: Record<
  IngredientRole,
  { label: string; selected: string; quiet: string }
> = {
  core: {
    label: "Core",
    selected: "bg-[#9a3412] text-white",
    quiet: "bg-[#fde8dc] text-[#9a3412]",
  },
  flexible: {
    label: "Flexible",
    selected: "bg-[#1e4d8c] text-white",
    quiet: "bg-[#e4eef8] text-[#1e4d8c]",
  },
  garnish: {
    label: "Garnish",
    selected: "bg-[#3f6212] text-white",
    quiet: "bg-[#e8f3d8] text-[#3f6212]",
  },
};

export const ROLES: IngredientRole[] = ["core", "flexible", "garnish"];
