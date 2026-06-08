"use client";

import Link from "next/link";
import { ArrowLeft, Download } from "lucide-react";

import { cn } from "@/lib/utils";
import { dealExportUrl } from "@/lib/api";

export type DashboardTab = "pipeline" | "termsheets" | "timeline" | "graph";

const TABS: { key: DashboardTab; label: string; href: (id: string) => string }[] = [
  { key: "pipeline", label: "Pipeline", href: (id) => `/deals/${id}/pipeline` },
  { key: "termsheets", label: "Term sheets", href: (id) => `/deals/${id}/termsheets` },
  { key: "timeline", label: "Timeline", href: (id) => `/deals/${id}/timeline` },
  { key: "graph", label: "Graph", href: (id) => `/deals/${id}/graph` },
];

export function DealDashboardNav({
  dealId,
  active,
}: {
  dealId: string;
  active: DashboardTab;
}) {
  return (
    <div className="flex flex-col gap-3">
      <Link
        href={`/deals/${dealId}`}
        className="inline-flex w-fit items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to deal
      </Link>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <nav className="flex flex-wrap items-center gap-1 rounded-lg border border-border bg-card p-1">
          {TABS.map((tab) => (
            <Link
              key={tab.key}
              href={tab.href(dealId)}
              aria-current={tab.key === active ? "page" : undefined}
              className={cn(
                "rounded-md px-3 py-1.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-purple",
                tab.key === active
                  ? "bg-brand-purple text-white"
                  : "text-muted-foreground hover:bg-secondary hover:text-foreground"
              )}
            >
              {tab.label}
            </Link>
          ))}
        </nav>
        <a
          href={dealExportUrl(dealId)}
          className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm font-medium text-foreground hover:bg-secondary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-purple"
        >
          <Download className="h-4 w-4" />
          Export
        </a>
      </div>
    </div>
  );
}
