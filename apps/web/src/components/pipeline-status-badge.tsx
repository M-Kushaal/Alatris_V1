import { cn } from "@/lib/utils";
import type { PipelineStatus } from "@/lib/api";

const STATUS_LABELS: Record<PipelineStatus, string> = {
  approached: "Approached",
  nda_signed: "NDA signed",
  cim_sent: "CIM sent",
  ioi_received: "IOI received",
  term_sheet_received: "Term sheet",
  declined: "Declined",
};

const STATUS_STYLES: Record<PipelineStatus, string> = {
  approached: "bg-secondary text-muted-foreground",
  nda_signed: "bg-brand-purple/10 text-brand-purple",
  cim_sent: "bg-brand-purple/10 text-brand-purple",
  ioi_received: "bg-brand-purple/15 text-brand-purple",
  term_sheet_received: "bg-status-ready/10 text-status-ready",
  declined: "bg-status-failed/10 text-status-failed",
};

export function PipelineStatusBadge({ status }: { status: PipelineStatus }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
        STATUS_STYLES[status]
      )}
    >
      {STATUS_LABELS[status]}
    </span>
  );
}

export function SilentFlag({ days }: { days: number }) {
  return (
    <span
      className="inline-flex items-center gap-1 text-xs font-medium text-brand-orange"
      title={`No communication for ${days} days`}
    >
      <span className="h-2 w-2 rounded-full bg-brand-orange" aria-hidden="true" />
      Silent {days}d
    </span>
  );
}
