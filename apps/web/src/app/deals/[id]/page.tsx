"use client";

import { use } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  CalendarClock,
  Database,
  Mailbox,
  MessageSquare,
  Network,
  ShieldCheck,
  Table2,
  Users,
} from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { StageBadge } from "@/components/stage-badge";
import { SyncIndicator } from "@/components/sync-indicator";
import { DealOverview } from "@/components/deal-overview";
import { OnboardingSummaryCard } from "@/components/onboarding-summary-card";
import { PipelineMiniSummary } from "@/components/pipeline-mini-summary";
import { TermSheetMatrix } from "@/components/term-sheet-matrix";
import {
  ItemTypeBadge,
  StatusBadge,
  SubTypeBadge,
} from "@/components/item-badges";
import { getDeal, listItems, type ItemOut } from "@/lib/api";

export default function DealDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const { data: deal, isLoading, isError, error } = useQuery({
    queryKey: ["deal", id],
    queryFn: () => getDeal(id),
  });

  const { data: items = [] } = useQuery({
    queryKey: ["items", id],
    queryFn: () => listItems(id),
    // Keep the overview live while uploads are still processing.
    refetchInterval: (query) => {
      const data = query.state.data as ItemOut[] | undefined;
      return data?.some((item) => item.status === "processing") ? 2000 : false;
    },
  });

  const recentItems = items.slice(0, 5);

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <Link
        href="/deals"
        className="inline-flex w-fit items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to deals
      </Link>

      {isLoading ? (
        <div className="rounded-xl border border-border bg-card p-12 text-center text-sm text-muted-foreground">
          Loading deal…
        </div>
      ) : isError ? (
        <div className="rounded-xl border border-status-failed/30 bg-status-failed/5 p-12 text-center text-sm text-status-failed">
          {error instanceof Error
            ? `Could not load deal: ${error.message}`
            : "Could not load deal."}
        </div>
      ) : deal ? (
        <>
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-col gap-2">
              <div className="flex items-center gap-3">
                <h2 className="text-2xl font-semibold tracking-tight text-foreground">
                  {deal.codename}
                </h2>
                <StageBadge stage={deal.stage} />
              </div>
              <code className="text-sm text-muted-foreground">
                {deal.ingest_address}
              </code>
            </div>
            <div className="flex items-center gap-3">
              <SyncIndicator itemCount={deal.item_count} />
              <Link
                href={`/deals/${id}/scope`}
                className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-2 text-sm font-medium text-foreground hover:bg-secondary"
              >
                <Mailbox className="h-4 w-4" />
                Scope
              </Link>
              <Link
                href={`/deals/${id}/review`}
                className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-2 text-sm font-medium text-foreground hover:bg-secondary"
              >
                <ShieldCheck className="h-4 w-4" />
                Review
              </Link>
              <Link
                href={`/deals/${id}/ask`}
                className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-2 text-sm font-medium text-foreground hover:bg-secondary"
              >
                <MessageSquare className="h-4 w-4" />
                Ask
              </Link>
              <Link
                href={`/deals/${id}/database`}
                className="inline-flex items-center gap-1.5 rounded-md bg-brand-purple px-3 py-2 text-sm font-medium text-white hover:bg-brand-purple-dark"
              >
                <Database className="h-4 w-4" />
                Database
              </Link>
            </div>
          </div>

          <nav className="flex flex-wrap items-center gap-1 rounded-lg border border-border bg-card p-1">
            {[
              { href: `/deals/${id}/pipeline`, label: "Pipeline", icon: Users },
              { href: `/deals/${id}/termsheets`, label: "Term sheets", icon: Table2 },
              { href: `/deals/${id}/timeline`, label: "Timeline", icon: CalendarClock },
              { href: `/deals/${id}/graph`, label: "Graph", icon: Network },
            ].map((tab) => (
              <Link
                key={tab.href}
                href={tab.href}
                className="inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-purple"
              >
                <tab.icon className="h-4 w-4" />
                {tab.label}
              </Link>
            ))}
          </nav>

          <div className="animate-rise-in flex flex-col gap-6">
          <OnboardingSummaryCard dealId={id} />

          <DealOverview items={items} />

          <PipelineMiniSummary dealId={id} />

          <TermSheetMatrix items={items} />

          <Card className="border-border">
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className="text-base">Recent items</CardTitle>
              <Link
                href={`/deals/${id}/database`}
                className="text-sm text-brand-purple hover:underline"
              >
                View all
              </Link>
            </CardHeader>
            <CardContent>
              {recentItems.length === 0 ? (
                <div className="flex flex-col items-center justify-center gap-2 py-12 text-center">
                  <p className="text-sm font-medium text-foreground">
                    No items yet
                  </p>
                  <p className="max-w-sm text-sm text-muted-foreground">
                    Upload documents in the{" "}
                    <Link
                      href={`/deals/${id}/database`}
                      className="font-medium text-brand-purple hover:underline"
                    >
                      database view
                    </Link>{" "}
                    or forward email to{" "}
                    <span className="font-medium text-brand-purple">
                      {deal.ingest_address}
                    </span>
                    .
                  </p>
                </div>
              ) : (
                <ul className="flex flex-col divide-y divide-border">
                  {recentItems.map((item) => (
                    <li
                      key={item.id}
                      className="flex items-center justify-between gap-3 py-3"
                    >
                      <span className="truncate text-sm font-medium text-foreground">
                        {item.file_name ?? "Untitled"}
                      </span>
                      <span className="flex shrink-0 items-center gap-2">
                        <ItemTypeBadge itemType={item.item_type} />
                        <SubTypeBadge subType={item.sub_type} />
                        <StatusBadge status={item.status} />
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
          </div>
        </>
      ) : null}
    </div>
  );
}
