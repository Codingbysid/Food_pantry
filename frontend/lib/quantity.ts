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
): { remaining: string; unit: string; isOut: boolean } | null {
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

  if (isMass) {
    const diff = a * massFactor[aUnit] - u * massFactor[uUnit];
    if (diff <= 0) return { remaining: "0", unit: availUnit, isOut: true };
    if (aUnit === "kg" && diff >= 1000) {
      return { remaining: String(Math.round((diff / 1000) * 100) / 100), unit: "kg", isOut: false };
    }
    return { remaining: String(Math.round(diff * 100) / 100), unit: "g", isOut: false };
  }

  if (isVol) {
    const diff = a * volFactor[aUnit] - u * volFactor[uUnit];
    if (diff <= 0) return { remaining: "0", unit: availUnit, isOut: true };
    if (diff >= 1000) {
      return { remaining: String(Math.round((diff / 1000) * 100) / 100), unit: "L", isOut: false };
    }
    return { remaining: String(Math.round(diff * 100) / 100), unit: "ml", isOut: false };
  }

  const diff = a - u;
  return { remaining: String(Math.max(0, Math.round(diff * 100) / 100)), unit: availUnit, isOut: diff <= 0 };
}
