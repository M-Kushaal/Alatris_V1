"use client";

import { use } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, FileText, Mail, Mic, ScrollText } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { StageBadge } from "@/components/stage-badge";
import { StatCard } from "@/components/stat-card";
import { SyncIndicator } from "@/components/sync-indicator";
import { getDeal } from "@/lib/api";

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

  // Phase 0: every stat reads zero. These mirror the four item categories.
  const stats = [
    { label: "Emails", value: 0, icon: Mail },
    { label: "Documents", value: 0, icon: FileText },
    { label: "Transcripts", value: 0, icon: Mic },
    { label: "Term Sheets", value: 0, icon: ScrollText },
  ] as const;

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
            <SyncIndicator itemCount={deal.item_count} />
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
            <CardHeader>
              <CardTitle className="text-base">Recent items</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="flex flex-col items-center justify-center gap-2 py-12 text-center">
                <p className="text-sm font-medium text-foreground">
                  No items yet
                </p>
                <p className="max-w-sm text-sm text-muted-foreground">
                  Forward email and documents to{" "}
                  <span className="font-medium text-brand-purple">
                    {deal.ingest_address}
                  </span>{" "}
                  and they will appear here.
                </p>
              </div>
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  );
}
