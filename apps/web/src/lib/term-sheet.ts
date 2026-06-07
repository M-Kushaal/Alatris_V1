// Shared helpers for rendering the deterministically-extracted term-sheet fields.

import type { ItemOut } from "@/lib/api";

export const TERM_SHEET_FIELDS: { key: string; label: string }[] = [
  { key: "buyer_name", label: "Buyer" },
  { key: "price", label: "Price" },
  { key: "currency", label: "Currency" },
  { key: "structure", label: "Structure" },
  { key: "consideration", label: "Consideration" },
  { key: "earnout", label: "Earnout" },
  { key: "escrow", label: "Escrow" },
  { key: "exclusivity_days", label: "Exclusivity" },
  { key: "governing_law", label: "Governing law" },
  { key: "conditions", label: "Conditions" },
];

export function fieldValue(
  fields: Record<string, unknown> | undefined,
  key: string
): string | null {
  const value = fields?.[key];
  return value === undefined || value === null || value === ""
    ? null
    : String(value);
}

export function termSheets(items: ItemOut[]): ItemOut[] {
  return items.filter((item) => item.sub_type === "term_sheet");
}

export function buyerLabel(item: ItemOut): string {
  return (
    fieldValue(item.extracted_fields, "buyer_name") ??
    item.file_name ??
    "Term sheet"
  );
}

// Parse "$100m", "£250m", "USD 1.2bn" → millions, for value-range aggregation.
export function priceToMillions(price: string | null): number | null {
  if (!price) return null;
  const match = price
    .replace(/,/g, "")
    .match(/(\d+(?:\.\d+)?)\s*(bn|billion|mm|m|million|k|thousand)?/i);
  if (!match) return null;
  let value = parseFloat(match[1]);
  const unit = (match[2] ?? "").toLowerCase();
  if (unit.startsWith("b")) value *= 1000;
  else if (unit === "k" || unit === "thousand") value /= 1000;
  return value;
}

export function formatMillions(value: number): string {
  if (value >= 1000) {
    const bn = value / 1000;
    return `$${Number.isInteger(bn) ? bn.toFixed(0) : bn.toFixed(1)}bn`;
  }
  return `$${Number.isInteger(value) ? value.toFixed(0) : value.toFixed(1)}m`;
}

export interface DealValueRange {
  low: number;
  high: number;
  label: string;
}

export function valueRange(items: ItemOut[]): DealValueRange | null {
  const prices = termSheets(items)
    .map((item) => priceToMillions(fieldValue(item.extracted_fields, "price")))
    .filter((n): n is number => n !== null);
  if (prices.length === 0) return null;
  const low = Math.min(...prices);
  const high = Math.max(...prices);
  const label =
    low === high
      ? formatMillions(low)
      : `${formatMillions(low)} – ${formatMillions(high)}`;
  return { low, high, label };
}
