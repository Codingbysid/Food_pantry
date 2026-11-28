import type { StockStatus, TrackingMode } from "./pantry";

export const UNITS = ["g", "kg", "ml", "L", "count"] as const;
export type Unit = (typeof UNITS)[number];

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

  let aBase = a;
  let uBase = u;
  const aUnit = availUnit.toLowerCase();
  const uUnit = usageUnit.toLowerCase();

  const isMass = ["g", "kg"].includes(aUnit) && ["g", "kg"].includes(uUnit);
  const isVol = ["ml", "l"].includes(aUnit) && ["ml", "l"].includes(uUnit);
  const isCount = aUnit === "count" && uUnit === "count";

  if (!isMass && !isVol && !isCount && aUnit !== uUnit) {
    return null;
  }

  if (isMass) {
    if (aUnit === "kg") aBase = a * 1000;
    if (uUnit === "kg") uBase = u * 1000;
    const diff = aBase - uBase;
    if (diff <= 0) return { remaining: "0", unit: availUnit, isOut: true };
    if (availUnit === "kg" && diff >= 1000) {
      return { remaining: String(Math.round((diff / 1000) * 100) / 100), unit: "kg", isOut: false };
    }
    return { remaining: String(Math.round(diff * 100) / 100), unit: "g", isOut: false };
  }

  if (isVol) {
    if (aUnit === "l") aBase = a * 1000;
    if (uUnit === "l") uBase = u * 1000;
    const diff = aBase - uBase;
    if (diff <= 0) return { remaining: "0", unit: availUnit, isOut: true };
    if (availUnit === "l" && diff >= 1000) {
      return { remaining: String(Math.round((diff / 1000) * 100) / 100), unit: "L", isOut: false };
    }
    return { remaining: String(Math.round(diff * 100) / 100), unit: "ml", isOut: false };
  }

  const diff = a - u;
  return { remaining: String(Math.max(0, Math.round(diff * 100) / 100)), unit: availUnit, isOut: diff <= 0 };
}
