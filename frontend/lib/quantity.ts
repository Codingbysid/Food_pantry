import type { StockStatus, TrackingMode } from "./pantry";

export const UNITS = ["g", "kg", "ml", "L", "count"] as const;
export type Unit = (typeof UNITS)[number];

const UNIT_ALIASES: Record<string, Unit> = {
  g: "g",
  gram: "g",
  grams: "g",
  kg: "kg",
  kilogram: "kg",
  kilograms: "kg",
  ml: "ml",
  milliliter: "ml",
  millilitre: "ml",
  milliliters: "ml",
  millilitres: "ml",
  l: "L",
  liter: "L",
  litre: "L",
  liters: "L",
  litres: "L",
  count: "count",
  egg: "count",
  eggs: "count",
  clove: "count",
  cloves: "count",
};

export function parseLabelFields(label?: string | null): { quantity: string; unit: Unit } | null {
  const raw = (label || "").trim();
  if (!raw || ["enough", "low", "out", "unknown"].includes(raw.toLowerCase())) return null;
  const match = raw.match(/^(\d+(?:\.\d+)?)\s*([A-Za-z]+)?$/);
  if (!match) return null;
  const unitToken = (match[2] || "count").toLowerCase();
  const unit = UNIT_ALIASES[unitToken];
  if (!unit) return null;
  return { quantity: match[1], unit };
}

export function formatStockDisplay(item: {
  name?: string;
  tracking_mode?: TrackingMode;
  quantity?: string | number | null;
  unit?: string | null;
  stock_status?: StockStatus;
  quantity_label?: string | null;
}): string {
  const mode = item.tracking_mode ?? (item.quantity ? "exact" : "approximate");
  if (mode === "exact" && item.quantity !== undefined && item.quantity !== null && item.quantity !== "" && item.unit) {
    const qtyStr = typeof item.quantity === "number" ? String(item.quantity) : item.quantity;
    const amount = `${qtyStr} ${item.unit}`;
    const status = (item.stock_status || "").toLowerCase();
    if (status === "out" || qtyStr === "0" || qtyStr === "0.0") {
      return `${amount} · Out`;
    }
    if (status === "low") {
      return `${amount} left · Low`;
    }
    return amount;
  }
  const status = (item.stock_status || "").toLowerCase();
  if (["enough", "low", "out"].includes(status)) {
    return status.charAt(0).toUpperCase() + status.slice(1);
  }
  const label = (item.quantity_label || "").trim();
  if (label && !["enough", "low", "out", "unknown"].includes(label.toLowerCase())) {
    return label;
  }
  return "Enough";
}

export function calculateRemaining(
  availQty?: string | number | null,
  availUnit?: string | null,
  usageQty?: string | number | null,
  usageUnit?: string | null
): {
  remaining: string;
  unit: string;
  isOut: boolean;
  shortfall: string | null;
  shortfallUnit: string | null;
} | null {
  if (availQty === undefined || availQty === null || availQty === "" || !availUnit) return null;
  if (usageQty === undefined || usageQty === null || usageQty === "" || !usageUnit) return null;

  const a = parseFloat(String(availQty));
  const u = parseFloat(String(usageQty));
  if (isNaN(a) || isNaN(u)) return null;

  const aUnit = availUnit.trim().toLowerCase();
  const uUnit = usageUnit.trim().toLowerCase();

  const massFactor: Record<string, number> = { g: 1, gram: 1, grams: 1, kg: 1000, kilogram: 1000, kilograms: 1000 };
  const volFactor: Record<string, number> = {
    ml: 1,
    milliliter: 1,
    millilitre: 1,
    milliliters: 1,
    millilitres: 1,
    l: 1000,
    liter: 1000,
    litre: 1000,
    liters: 1000,
    litres: 1000,
    tsp: 5,
    teaspoon: 5,
    teaspoons: 5,
    tbsp: 15,
    tbs: 15,
    tablespoon: 15,
    tablespoons: 15,
    "fl oz": 29.57,
    floz: 29.57,
    "fl. oz.": 29.57,
    cup: 240,
    cups: 240,
  };

  const isMass = aUnit in massFactor && uUnit in massFactor;
  const isVol = aUnit in volFactor && uUnit in volFactor;
  const isCount = aUnit === "count" && uUnit === "count";

  if (!isMass && !isVol && !isCount && aUnit !== uUnit) {
    return null;
  }

  const fmt = (val: number) => String(Math.round(val * 100) / 100);

  if (isMass) {
    const diff = a * massFactor[aUnit] - u * massFactor[uUnit];
    if (diff < 0) {
      const over = Math.abs(diff);
      return {
        remaining: "0",
        unit: availUnit,
        isOut: true,
        shortfall: over >= 1000 ? fmt(over / 1000) : fmt(over),
        shortfallUnit: over >= 1000 ? "kg" : "g",
      };
    }
    if (diff === 0) {
      return { remaining: "0", unit: availUnit, isOut: true, shortfall: null, shortfallUnit: null };
    }
    if (aUnit === "kg" && diff >= 1000) {
      return { remaining: fmt(diff / 1000), unit: "kg", isOut: false, shortfall: null, shortfallUnit: null };
    }
    return { remaining: fmt(diff), unit: "g", isOut: false, shortfall: null, shortfallUnit: null };
  }

  if (isVol) {
    const diff = a * volFactor[aUnit] - u * volFactor[uUnit];
    if (diff < 0) {
      const over = Math.abs(diff);
      return {
        remaining: "0",
        unit: availUnit,
        isOut: true,
        shortfall: over >= 1000 ? fmt(over / 1000) : fmt(over),
        shortfallUnit: over >= 1000 ? "L" : "ml",
      };
    }
    if (diff === 0) {
      return { remaining: "0", unit: availUnit, isOut: true, shortfall: null, shortfallUnit: null };
    }
    if (diff >= 1000) {
      return { remaining: fmt(diff / 1000), unit: "L", isOut: false, shortfall: null, shortfallUnit: null };
    }
    return { remaining: fmt(diff), unit: "ml", isOut: false, shortfall: null, shortfallUnit: null };
  }

  const diff = a - u;
  if (diff < 0) {
    return {
      remaining: "0",
      unit: availUnit,
      isOut: true,
      shortfall: fmt(Math.abs(diff)),
      shortfallUnit: availUnit,
    };
  }
  return { remaining: fmt(diff), unit: availUnit, isOut: diff === 0, shortfall: null, shortfallUnit: null };
}

function normalizePantryGroupName(name: string): string {
  const cleaned = (name || "")
    .toLowerCase()
    .replace(/\([^)]*\)/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!cleaned) return "";
  const parts = cleaned.split(" ");
  const last = parts[parts.length - 1];
  if (last.length > 4 && last.endsWith("ies")) {
    parts[parts.length - 1] = `${last.slice(0, -3)}y`;
  } else if (last.length > 4 && (last.endsWith("ches") || last.endsWith("shes") || last.endsWith("xes") || last.endsWith("oes"))) {
    parts[parts.length - 1] = last.slice(0, -2);
  } else if (last.length > 3 && last.endsWith("s") && !last.endsWith("ss") && !last.endsWith("us") && !last.endsWith("is")) {
    parts[parts.length - 1] = last.slice(0, -1);
  }
  return parts.join(" ");
}

export function computeCombinedPantryTotals(
  items: Array<{
    id?: string;
    name: string;
    tracking_mode?: string | null;
    quantity?: string | number | null;
    unit?: string | null;
    stock_status?: string | null;
  }>,
): Record<string, { display: string; count: number }> {
  const massFactor: Record<string, number> = { g: 1, gram: 1, grams: 1, kg: 1000, kilogram: 1000, kilograms: 1000 };
  const volFactor: Record<string, number> = {
    ml: 1,
    milliliter: 1,
    millilitre: 1,
    milliliters: 1,
    millilitres: 1,
    l: 1000,
    liter: 1000,
    litre: 1000,
    liters: 1000,
    litres: 1000,
    tsp: 5,
    teaspoon: 5,
    teaspoons: 5,
    tbsp: 15,
    tbs: 15,
    tablespoon: 15,
    tablespoons: 15,
    "fl oz": 29.57,
    floz: 29.57,
    "fl. oz.": 29.57,
    cup: 240,
    cups: 240,
  };
  const countUnits = new Set(["count", "egg", "eggs", "clove", "cloves"]);

  const groups = new Map<string, { family: "mass" | "volume" | "count"; baseSum: number; ids: string[] }>();

  for (const item of items) {
    if (!item.id) continue;
    const status = (item.stock_status || "").toLowerCase();
    if (status === "out") continue;
    const mode = item.tracking_mode ?? (item.quantity ? "exact" : "approximate");
    if (mode !== "exact") continue;
    if (item.quantity === undefined || item.quantity === null || item.quantity === "" || !item.unit) continue;

    const num = parseFloat(String(item.quantity));
    if (isNaN(num) || num <= 0) continue;

    const u = item.unit.trim().toLowerCase();
    let family: "mass" | "volume" | "count" | null = null;
    let base = 0;
    if (u in massFactor) {
      family = "mass";
      base = num * massFactor[u];
    } else if (u in volFactor) {
      family = "volume";
      base = num * volFactor[u];
    } else if (countUnits.has(u)) {
      family = "count";
      base = num;
    }
    if (!family) continue;

    const normName = normalizePantryGroupName(item.name);
    if (!normName) continue;
    const key = `${normName}::${family}`;
    const existing = groups.get(key);
    if (existing) {
      existing.baseSum += base;
      existing.ids.push(item.id);
    } else {
      groups.set(key, { family, baseSum: base, ids: [item.id] });
    }
  }

  const fmt = (val: number) => String(Math.round(val * 100) / 100);
  const out: Record<string, { display: string; count: number }> = {};

  for (const group of groups.values()) {
    if (group.ids.length <= 1) continue;
    let display = "";
    if (group.family === "mass") {
      display = group.baseSum >= 1000 ? `${fmt(group.baseSum / 1000)} kg` : `${fmt(group.baseSum)} g`;
    } else if (group.family === "volume") {
      display = group.baseSum >= 1000 ? `${fmt(group.baseSum / 1000)} L` : `${fmt(group.baseSum)} ml`;
    } else {
      display = `${fmt(group.baseSum)} count`;
    }
    for (const id of group.ids) {
      out[id] = { display, count: group.ids.length };
    }
  }
  return out;
}
