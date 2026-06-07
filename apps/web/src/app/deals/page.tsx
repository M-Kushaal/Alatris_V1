"use client";

import { useQuery } from "@tanstack/react-query";

import { DealCard } from "@/components/deal-card";
import { NewDealDialog } from "@/components/new-deal-dialog";
import { Skeleton } from "@/components/ui/skeleton";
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
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, index) => (
            <div key={index} className="surface flex flex-col gap-4 p-5">
              <Skeleton className="h-3 w-20" />
              <Skeleton className="h-6 w-40" />
              <Skeleton className="h-7 w-full rounded-md" />
              <div className="flex items-center justify-between">
                <Skeleton className="h-5 w-20 rounded-full" />
                <Skeleton className="h-8 w-10" />
              </div>
            </div>
          ))}
        </div>
      ) : isError ? (
        <div className="rounded-xl border border-status-failed/30 bg-status-failed/5 p-12 text-center text-sm text-status-failed">
          {error instanceof Error
            ? `Could not load deals: ${error.message}`
            : "Could not load deals."}
        </div>
      ) : (data ?? []).length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-border bg-card p-12 text-center">
          <p className="text-sm font-medium text-foreground">No deals yet</p>
          <p className="text-sm text-muted-foreground">
            Create your first deal to start ingesting documents.
          </p>
        </div>
      ) : (
        <div className="animate-rise-in grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {(data ?? []).map((deal) => (
            <DealCard key={deal.id} deal={deal} />
          ))}
        </div>
      )}
    </div>
  );
}
