import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { ItemStatus, ItemType, SubType } from "@/lib/api";

const ITEM_TYPE_LABELS: Record<ItemType, string> = {
  email: "Email",
  document: "Document",
  transcript: "Transcript",
};

const SUB_TYPE_LABELS: Record<SubType, string> = {
  term_sheet: "Term Sheet",
  cim: "CIM",
  teaser: "Teaser",
  nda: "NDA",
  ioi: "IOI",
  loi: "LOI",
  model: "Model",
  research: "Research",
};

const STATUS_STYLES: Record<ItemStatus, string> = {
  processing: "bg-status-processing/10 text-status-processing",
  ready: "bg-status-ready/10 text-status-ready",
  failed: "bg-status-failed/10 text-status-failed",
};

const STATUS_LABELS: Record<ItemStatus, string> = {
  processing: "Processing",
  ready: "Ready",
  failed: "Failed",
};

export function ItemTypeBadge({ itemType }: { itemType: ItemType }) {
  return (
    <Badge variant="secondary" className="border-transparent">
      {ITEM_TYPE_LABELS[itemType]}
    </Badge>
  );
}

export function SubTypeBadge({ subType }: { subType: SubType | null }) {
  if (!subType) {
    return <span className="text-muted-foreground">—</span>;
  }
  return (
    <Badge
      variant="secondary"
      className="border-transparent bg-accent text-brand-purple-dark"
    >
      {SUB_TYPE_LABELS[subType]}
    </Badge>
  );
}

export function StatusBadge({ status }: { status: ItemStatus }) {
  return (
    <Badge
      variant="secondary"
      className={cn("border-transparent", STATUS_STYLES[status])}
    >
      {status === "processing" ? (
        <span className="mr-1 inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-current" />
      ) : null}
      {STATUS_LABELS[status]}
    </Badge>
  );
}
