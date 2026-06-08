"use client";

import { use, useState } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  CalendarClock,
  FileText,
  Mail,
  Mic,
} from "lucide-react";

import { DealDashboardNav } from "@/components/deal-dashboard-nav";
import { Skeleton } from "@/components/ui/skeleton";
import { getTimelineView, type TimelineRow } from "@/lib/api";
import { cn } from "@/lib/utils";

type Filter = "all" | "email" | "document" | "transcript";

const FILTERS: { key: Filter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "email", label: "Email" },
  { key: "document", label: "Documents" },
  { key: "transcript", label: "Transcripts" },
];

function fmtDate(iso: string | null): string {
  if (!iso) return "Undated";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? "Undated"
    : d.toLocaleDateString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
      });
}

function rowIcon(row: TimelineRow) {
  if (row.is_gap) return AlertTriangle;
  if (row.item_type === "email") return Mail;
  if (row.item_type === "transcript") return Mic;
  return FileText;
}

export default function TimelinePage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const [filter, setFilter] = useState<Filter>("all");

  const { data, isLoading, isError, error, fetchNextPage, hasNextPage, isFetchingNextPage } =
    useInfiniteQuery({
      queryKey: ["timeline", id],
      queryFn: ({ pageParam }) => getTimelineView(id, pageParam),
      initialPageParam: null as string | null,
      getNextPageParam: (last) => last.next_cursor,
    });

  const rows = (data?.pages ?? []).flatMap((p) => p.rows);
  const visible = rows.filter(
    (r) => filter === "all" || r.is_gap || r.item_type === filter
  );

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-6">
      <DealDashboardNav dealId={id} active="timeline" />

      <div>
        <h2 className="flex items-center gap-2 text-2xl font-semibold tracking-tight text-foreground">
          <CalendarClock className="h-6 w-6 text-brand-purple" />
          Communication timeline
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Every item in chronological order. Coverage gaps appear inline.
        </p>
      </div>

      <div className="flex flex-wrap gap-1 rounded-lg border border-border bg-card p-1">
        {FILTERS.map((f) => (
          <button
            key={f.key}
            type="button"
            onClick={() => setFilter(f.key)}
            className={cn(
              "rounded-md px-3 py-1.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-purple",
              filter === f.key
                ? "bg-brand-purple text-white"
                : "text-muted-foreground hover:bg-secondary hover:text-foreground"
            )}
          >
            {f.label}
          </button>
        ))}
      </div>

      {isLoading ? (
        <div className="flex flex-col gap-2">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-16 w-full rounded-lg" />
          ))}
        </div>
      ) : isError ? (
        <div className="rounded-xl border border-status-failed/30 bg-status-failed/5 p-12 text-center text-sm text-status-failed">
          {error instanceof Error ? error.message : "Could not load the timeline."}
        </div>
      ) : visible.length === 0 ? (
        <div className="rounded-xl border border-dashed border-border bg-card p-12 text-center">
          <p className="text-sm font-medium text-foreground">Nothing here yet</p>
          <p className="mx-auto mt-1 max-w-sm text-sm text-muted-foreground">
            Items appear on the timeline as they are ingested for this deal.
          </p>
        </div>
      ) : (
        <ol className="flex flex-col gap-2">
          {visible.map((row) => {
            const Icon = rowIcon(row);
            return (
              <li
                key={row.item_id}
                className={cn(
                  "flex items-start gap-3 rounded-lg border bg-card px-4 py-3",
                  row.is_gap
                    ? "border-brand-orange/40 bg-brand-orange/5"
                    : "border-border"
                )}
              >
                <Icon
                  className={cn(
                    "mt-0.5 h-4 w-4 shrink-0",
                    row.is_gap ? "text-brand-orange" : "text-brand-purple"
                  )}
                />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-3">
                    <span className="truncate text-sm font-medium text-foreground">
                      {row.title ?? "Untitled"}
                    </span>
                    <span className="shrink-0 text-xs text-muted-foreground">
                      {fmtDate(row.item_ts)}
                    </span>
                  </div>
                  {row.snippet ? (
                    <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">
                      {row.snippet}
                    </p>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ol>
      )}

      {hasNextPage ? (
        <button
          type="button"
          onClick={() => fetchNextPage()}
          disabled={isFetchingNextPage}
          className="mx-auto rounded-md border border-border px-4 py-2 text-sm font-medium text-foreground hover:bg-secondary disabled:opacity-50"
        >
          {isFetchingNextPage ? "Loading…" : "Load more"}
        </button>
      ) : null}
    </div>
  );
}
