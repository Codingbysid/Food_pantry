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
