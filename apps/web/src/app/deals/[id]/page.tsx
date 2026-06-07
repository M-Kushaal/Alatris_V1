"use client";

import { use } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  Database,
  FileText,
  Mail,
  Mic,
  ScrollText,
} from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { StageBadge } from "@/components/stage-badge";
import { StatCard } from "@/components/stat-card";
import { SyncIndicator } from "@/components/sync-indicator";
import {
  ItemTypeBadge,
  StatusBadge,
  SubTypeBadge,
} from "@/components/item-badges";
import { getDeal, listItems } from "@/lib/api";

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
  });

  // Real counts across the four item categories.
  const stats = [
    {
      label: "Emails",
      value: items.filter((i) => i.item_type === "email").length,
      icon: Mail,
    },
    {
      label: "Documents",
      value: items.filter((i) => i.item_type === "document").length,
      icon: FileText,
    },
    {
      label: "Transcripts",
      value: items.filter((i) => i.item_type === "transcript").length,
      icon: Mic,
    },
    {
      label: "Term Sheets",
      value: items.filter((i) => i.sub_type === "term_sheet").length,
      icon: ScrollText,
    },
  ] as const;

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
                href={`/deals/${id}/database`}
                className="inline-flex items-center gap-1.5 rounded-md bg-brand-purple px-3 py-2 text-sm font-medium text-white hover:bg-brand-purple-dark"
              >
                <Database className="h-4 w-4" />
                Database
              </Link>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {stats.map((stat) => (
              <StatCard
                key={stat.label}
                label={stat.label}
                value={stat.value}
                icon={stat.icon}
              />
            ))}
          </div>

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
        </>
      ) : null}
    </div>
  );
}
