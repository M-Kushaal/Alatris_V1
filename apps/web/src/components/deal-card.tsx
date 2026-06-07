"use client";

import Link from "next/link";
import { ArrowUpRight } from "lucide-react";

import { StageBadge } from "@/components/stage-badge";
import type { DealOut } from "@/lib/api";

function formatActivity(value: string | null): string {
  if (!value) return "No activity yet";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "No activity yet";
  return date.toLocaleDateString(undefined, { dateStyle: "medium" });
}

const MANDATE_LABEL: Record<string, string> = {
  sell_side: "Sell-side",
  buy_side: "Buy-side",
};

export function DealCard({ deal }: { deal: DealOut }) {
  return (
    <Link
      href={`/deals/${deal.id}`}
      className="group surface-interactive flex flex-col gap-4 p-5"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            {MANDATE_LABEL[deal.mandate_type] ?? deal.mandate_type}
          </span>
          <h3 className="text-lg font-semibold tracking-tight text-foreground">
            {deal.codename}
          </h3>
        </div>
        <ArrowUpRight className="h-4 w-4 text-muted-foreground transition-colors group-hover:text-brand-purple" />
      </div>

      <code className="truncate rounded-md bg-secondary px-2 py-1 text-xs text-brand-purple-dark">
        {deal.ingest_address}
      </code>

      <div className="flex items-center justify-between">
        <StageBadge stage={deal.stage} />
        <div className="text-right">
          <p className="text-sm font-semibold tabular-nums text-foreground">
            {deal.item_count}
          </p>
          <p className="text-xs text-muted-foreground">items</p>
        </div>
      </div>

      <p className="text-xs text-muted-foreground">
        {formatActivity(deal.last_activity_at)}
      </p>
    </Link>
  );
}
