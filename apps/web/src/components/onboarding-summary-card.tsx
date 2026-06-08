"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw, Sparkles, X } from "lucide-react";

import { Card, CardContent } from "@/components/ui/card";
import {
  getOnboardingSummary,
  regenerateOnboardingSummary,
} from "@/lib/api";

export function OnboardingSummaryCard({ dealId }: { dealId: string }) {
  const queryClient = useQueryClient();
  const [dismissed, setDismissed] = useState(false);

  const { data: summary, isLoading } = useQuery({
    queryKey: ["onboarding-summary", dealId],
    queryFn: () => getOnboardingSummary(dealId),
  });

  const regenerate = useMutation({
    mutationFn: () => regenerateOnboardingSummary(dealId),
    onSuccess: (data) =>
      queryClient.setQueryData(["onboarding-summary", dealId], data),
  });

  if (dismissed) return null;

  // Nothing generated yet: offer a one-click generate (real backfill triggers
  // this automatically once a connector is wired).
  if (!isLoading && !summary) {
    return (
      <Card className="border-dashed border-border">
        <CardContent className="flex flex-wrap items-center justify-between gap-3">
          <p className="flex items-center gap-2 text-sm text-muted-foreground">
            <Sparkles className="h-4 w-4 text-brand-purple" />
            Generate a &quot;here&apos;s what we found&quot; summary of this deal.
          </p>
          <button
            type="button"
            onClick={() => regenerate.mutate()}
            disabled={regenerate.isPending}
            className="rounded-md bg-brand-purple px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-purple-dark disabled:opacity-50"
          >
            {regenerate.isPending ? "Generating…" : "Generate summary"}
          </button>
        </CardContent>
      </Card>
    );
  }

  if (!summary) return null;

  return (
    <Card className="border-brand-purple/30 bg-brand-purple/[0.03]">
      <CardContent className="flex flex-col gap-3">
        <div className="flex items-start justify-between gap-3">
          <p className="flex items-center gap-2 text-sm font-semibold text-foreground">
            <Sparkles className="h-4 w-4 text-brand-purple" />
            Here&apos;s what we found
          </p>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => regenerate.mutate()}
              disabled={regenerate.isPending}
              title="Regenerate"
              className="rounded-md p-1 text-muted-foreground hover:bg-secondary hover:text-foreground disabled:opacity-50"
            >
              <RefreshCw
                className={`h-4 w-4 ${regenerate.isPending ? "animate-spin" : ""}`}
              />
            </button>
            <button
              type="button"
              onClick={() => setDismissed(true)}
              title="Dismiss"
              className="rounded-md p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <p className="text-sm text-foreground">{summary.headline}</p>

        <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm text-muted-foreground">
          <span>
            <strong className="text-foreground">{summary.buyers_count}</strong>{" "}
            buyers
            {summary.buyers_silent > 0 ? (
              <span className="text-brand-orange"> ({summary.buyers_silent} silent)</span>
            ) : null}
          </span>
          <span>
            <strong className="text-foreground">{summary.termsheets_count}</strong>{" "}
            term sheets
          </span>
          <span>
            <strong className="text-foreground">
              {summary.communications_count}
            </strong>{" "}
            communications
          </span>
          <span>
            <strong className="text-foreground">{summary.items_count}</strong> items
          </span>
        </div>

        {summary.termsheet_teaser ? (
          <p className="text-sm text-muted-foreground">{summary.termsheet_teaser}</p>
        ) : null}

        {summary.coverage_gaps.length > 0 ? (
          <p className="text-sm text-brand-orange">
            {summary.coverage_gaps.length} coverage gap
            {summary.coverage_gaps.length === 1 ? "" : "s"} detected.
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}
