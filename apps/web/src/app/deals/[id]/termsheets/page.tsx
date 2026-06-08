"use client";

import { use } from "react";
import { useQuery } from "@tanstack/react-query";
import { Flag, Table2 } from "lucide-react";

import { DealDashboardNav } from "@/components/deal-dashboard-nav";
import { Skeleton } from "@/components/ui/skeleton";
import { getTermsheetMatrix, type TermsheetRow } from "@/lib/api";
import { cn } from "@/lib/utils";

function priceValue(raw: string | null | undefined): number | null {
  if (!raw) return null;
  const digits = raw.replace(/[^0-9.]/g, "");
  if (!digits) return null;
  const n = Number.parseFloat(digits);
  return Number.isFinite(n) ? n : null;
}

export default function TermsheetsPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["termsheets", id],
    queryFn: () => getTermsheetMatrix(id),
  });

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-6">
      <DealDashboardNav dealId={id} active="termsheets" />

      <div>
        <h2 className="flex items-center gap-2 text-2xl font-semibold tracking-tight text-foreground">
          <Table2 className="h-6 w-6 text-brand-purple" />
          Term sheet comparison
        </h2>
        <p className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted-foreground">
          <span>Term sheets as columns, terms as rows.</span>
          <span className="inline-flex items-center gap-1.5">
            <Flag className="h-3.5 w-3.5 text-brand-orange" />
            low confidence — verify against source
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-sm bg-brand-purple/15" />
            highest / lowest price (not a recommendation)
          </span>
        </p>
      </div>

      {isLoading ? (
        <Skeleton className="h-64 w-full rounded-xl" />
      ) : isError ? (
        <div className="rounded-xl border border-status-failed/30 bg-status-failed/5 p-12 text-center text-sm text-status-failed">
          {error instanceof Error ? error.message : "Could not load term sheets."}
        </div>
      ) : !data || data.rows.length === 0 ? (
        <div className="rounded-xl border border-dashed border-border bg-card p-12 text-center">
          <p className="text-sm font-medium text-foreground">No term sheets yet</p>
          <p className="mx-auto mt-1 max-w-sm text-sm text-muted-foreground">
            Upload or ingest a term sheet and its parsed terms will appear here
            side by side.
          </p>
        </div>
      ) : (
        <Matrix rows={data.rows} columns={data.columns} />
      )}
    </div>
  );
}

function Matrix({
  rows,
  columns,
}: {
  rows: TermsheetRow[];
  columns: { key: string; label: string }[];
}) {
  // Min/max price highlight across the term sheets (neutral, not advisory).
  const prices = rows.map((r) => priceValue(r.fields.price));
  const valid = prices.filter((p): p is number => p !== null);
  const min = valid.length ? Math.min(...valid) : null;
  const max = valid.length ? Math.max(...valid) : null;

  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card">
      <table className="w-full min-w-[640px] text-sm">
        <thead className="bg-secondary/60 text-xs uppercase tracking-wide text-muted-foreground">
          <tr>
            <th className="sticky left-0 z-10 bg-secondary/60 px-4 py-2.5 text-left">
              Term
            </th>
            {rows.map((row) => (
              <th key={row.item_id} className="px-4 py-2.5 text-left">
                {row.buyer_name ?? "Unknown buyer"}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {columns.map((col) => (
            <tr key={col.key} className="border-t border-border">
              <td className="sticky left-0 z-10 bg-card px-4 py-3 font-medium text-muted-foreground">
                {col.label}
              </td>
              {rows.map((row, idx) => {
                const value = row.fields[col.key];
                const flagged = row.flagged_fields.includes(col.key);
                const source = row.sources[col.key];
                const isPrice = col.key === "price";
                const pv = isPrice ? prices[idx] : null;
                const highlight =
                  isPrice && pv !== null && (pv === min || pv === max) && min !== max;
                return (
                  <td
                    key={row.item_id}
                    title={source ?? undefined}
                    className={cn(
                      "px-4 py-3 text-foreground",
                      highlight && "bg-brand-purple/10"
                    )}
                  >
                    {value ? (
                      <span className="inline-flex items-center gap-1.5">
                        {value}
                        {flagged ? (
                          <Flag
                            className="h-3.5 w-3.5 shrink-0 text-brand-orange"
                            aria-label="low confidence, verify against source"
                          />
                        ) : null}
                      </span>
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
