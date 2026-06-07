"use client";

import { FileText, Layers, ScrollText, TrendingUp } from "lucide-react";

import {
  buyerLabel,
  fieldValue,
  termSheets,
  valueRange,
} from "@/lib/term-sheet";
import type { ItemOut } from "@/lib/api";

function MetricTile({
  label,
  value,
  icon: Icon,
  accent,
}: {
  label: string;
  value: string;
  icon: typeof FileText;
  accent: string;
}) {
  return (
    <div className="surface flex items-center gap-3.5 p-4">
      <div
        className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-white shadow-sm ${accent}`}
      >
        <Icon className="h-5 w-5" aria-hidden="true" />
      </div>
      <div className="min-w-0">
        <p className="truncate text-[1.6rem] font-semibold leading-tight tracking-tight tabular-nums text-foreground">
          {value}
        </p>
        <p className="text-xs text-muted-foreground">{label}</p>
      </div>
    </div>
  );
}

export function DealOverview({ items }: { items: ItemOut[] }) {
  const sheets = termSheets(items);
  const range = valueRange(items);
  const buyers = sheets
    .map((sheet) => ({
      id: sheet.id,
      label: buyerLabel(sheet),
      price: fieldValue(sheet.extracted_fields, "price"),
    }))
    .filter((buyer) => fieldValue({ buyer_name: buyer.label }, "buyer_name"));

  const processing = items.filter((i) => i.status === "processing").length;

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h3 className="text-sm font-semibold text-foreground">
          Here&apos;s what we found
        </h3>
        <p className="text-sm text-muted-foreground">
          {items.length === 0
            ? "No documents yet — upload files to populate this deal."
            : `${items.length} item${items.length === 1 ? "" : "s"} ingested${
                processing ? `, ${processing} still processing` : ""
              }.`}
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <MetricTile
          label="Total items"
          value={String(items.length)}
          icon={Layers}
          accent="bg-brand-purple"
        />
        <MetricTile
          label="Term sheets"
          value={String(sheets.length)}
          icon={ScrollText}
          accent="bg-brand-orange"
        />
        <MetricTile
          label="Active buyers"
          value={String(buyers.length)}
          icon={FileText}
          accent="bg-brand-purple-light"
        />
        <MetricTile
          label="Indicative value"
          value={range ? range.label : "—"}
          icon={TrendingUp}
          accent="bg-status-ready"
        />
      </div>

      {buyers.length > 0 ? (
        <div className="flex flex-wrap gap-2">
          {buyers.map((buyer) => (
            <div
              key={buyer.id}
              className="flex items-center gap-2 rounded-full border border-border bg-card px-3 py-1.5 text-sm"
            >
              <span className="font-medium text-foreground">{buyer.label}</span>
              {buyer.price ? (
                <span className="tabular-nums text-brand-purple">
                  {buyer.price}
                </span>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}
