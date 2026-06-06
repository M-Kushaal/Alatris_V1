"use client";

import { useQuery } from "@tanstack/react-query";

import { DealsTable } from "@/components/deals-table";
import { NewDealDialog } from "@/components/new-deal-dialog";
import { listDeals } from "@/lib/api";

export default function DealsPage() {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["deals"],
    queryFn: listDeals,
  });

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight text-foreground">
            Deals
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Active mandates and their ingestion workspaces.
          </p>
        </div>
        <NewDealDialog />
      </div>

      {isLoading ? (
        <div className="rounded-xl border border-border bg-card p-12 text-center text-sm text-muted-foreground">
          Loading deals…
        </div>
      ) : isError ? (
        <div className="rounded-xl border border-status-failed/30 bg-status-failed/5 p-12 text-center text-sm text-status-failed">
          {error instanceof Error
            ? `Could not load deals: ${error.message}`
            : "Could not load deals."}
        </div>
      ) : (
        <DealsTable deals={data ?? []} />
      )}
    </div>
  );
}
