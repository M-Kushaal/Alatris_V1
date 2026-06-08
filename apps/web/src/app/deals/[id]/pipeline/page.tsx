"use client";

import { use, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Users } from "lucide-react";

import { DealDashboardNav } from "@/components/deal-dashboard-nav";
import { EntityDrawer } from "@/components/entity-drawer";
import {
  PipelineStatusBadge,
  SilentFlag,
} from "@/components/pipeline-status-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { getPipelineView } from "@/lib/api";

function fmtDate(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleDateString();
}

export default function PipelinePage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const [activeEntity, setActiveEntity] = useState<string | null>(null);

  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["pipeline", id],
    queryFn: () => getPipelineView(id),
  });

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <DealDashboardNav dealId={id} active="pipeline" />

      <div>
        <h2 className="flex items-center gap-2 text-2xl font-semibold tracking-tight text-foreground">
          <Users className="h-6 w-6 text-brand-purple" />
          Buyer pipeline
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Status is derived from items linked to each buyer. A silent flag marks
          buyers with no communication for 14+ days.
        </p>
      </div>

      {isLoading ? (
        <div className="flex flex-col gap-2">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-12 w-full rounded-lg" />
          ))}
        </div>
      ) : isError ? (
        <div className="rounded-xl border border-status-failed/30 bg-status-failed/5 p-12 text-center text-sm text-status-failed">
          {error instanceof Error ? error.message : "Could not load the pipeline."}
        </div>
      ) : !data || data.rows.length === 0 ? (
        <div className="rounded-xl border border-dashed border-border bg-card p-12 text-center">
          <p className="text-sm font-medium text-foreground">No buyers yet</p>
          <p className="mx-auto mt-1 max-w-sm text-sm text-muted-foreground">
            Buyers appear here as term sheets and communications are ingested for
            this deal.
          </p>
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-border bg-card">
          <table className="w-full text-sm">
            <thead className="bg-secondary/60 text-xs uppercase tracking-wide text-muted-foreground">
              <tr>
                <th className="px-4 py-2.5 text-left">Buyer</th>
                <th className="px-4 py-2.5 text-left">Status</th>
                <th className="px-4 py-2.5 text-left">Last contact</th>
                <th className="px-4 py-2.5 text-right">Items</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row) => {
                const clickable = row.buyer_entity_id !== null;
                return (
                  <tr
                    key={`${row.buyer_name}-${row.buyer_entity_id ?? "x"}`}
                    tabIndex={clickable ? 0 : undefined}
                    onClick={
                      clickable
                        ? () => setActiveEntity(row.buyer_entity_id)
                        : undefined
                    }
                    onKeyDown={
                      clickable
                        ? (e) => {
                            if (e.key === "Enter")
                              setActiveEntity(row.buyer_entity_id);
                          }
                        : undefined
                    }
                    className={cnRow(clickable)}
                  >
                    <td className="px-4 py-3">
                      <div className="flex flex-col gap-0.5">
                        <span className="font-medium text-foreground">
                          {row.buyer_name}
                        </span>
                        {row.latest_snippet ? (
                          <span className="line-clamp-1 max-w-md text-xs text-muted-foreground">
                            {row.latest_snippet}
                          </span>
                        ) : null}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <PipelineStatusBadge status={row.status} />
                        {row.silent ? <SilentFlag days={row.silent_days} /> : null}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {fmtDate(row.last_contact_at)}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums text-foreground">
                      {row.items_count}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <EntityDrawer
        entityId={activeEntity}
        open={activeEntity !== null}
        onOpenChange={(next) => {
          if (!next) setActiveEntity(null);
        }}
      />
    </div>
  );
}

function cnRow(clickable: boolean): string {
  return [
    "border-t border-border transition-colors",
    clickable
      ? "cursor-pointer hover:bg-secondary/40 focus-visible:bg-secondary/40 focus-visible:outline-none"
      : "",
  ].join(" ");
}
