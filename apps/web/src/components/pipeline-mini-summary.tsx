"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { PipelineStatusBadge } from "@/components/pipeline-status-badge";
import { getPipelineView, type PipelineStatus } from "@/lib/api";

const ORDER: PipelineStatus[] = [
  "approached",
  "nda_signed",
  "cim_sent",
  "ioi_received",
  "term_sheet_received",
  "declined",
];

export function PipelineMiniSummary({ dealId }: { dealId: string }) {
  const { data } = useQuery({
    queryKey: ["pipeline", dealId],
    queryFn: () => getPipelineView(dealId),
  });

  if (!data || data.rows.length === 0) return null;

  const present = ORDER.filter((s) => (data.counts_by_status[s] ?? 0) > 0);
  const silent = data.rows.filter((r) => r.silent).length;

  return (
    <Card className="border-border">
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle className="text-base">Buyer pipeline</CardTitle>
        <Link
          href={`/deals/${dealId}/pipeline`}
          className="text-sm text-brand-purple hover:underline"
        >
          View pipeline
        </Link>
      </CardHeader>
      <CardContent className="flex flex-wrap items-center gap-3">
        {present.map((status) => (
          <span key={status} className="inline-flex items-center gap-1.5">
            <PipelineStatusBadge status={status} />
            <span className="text-sm tabular-nums text-muted-foreground">
              {data.counts_by_status[status]}
            </span>
          </span>
        ))}
        {silent > 0 ? (
          <span className="ml-auto text-sm text-brand-orange">
            {silent} silent
          </span>
        ) : null}
      </CardContent>
    </Card>
  );
}
