import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

// Maps a deal stage string to a calm, brand-aligned badge style.
const STAGE_STYLES: Record<string, string> = {
  sourcing: "bg-secondary text-brand-purple-dark",
  screening: "bg-accent text-brand-purple-dark",
  diligence: "bg-brand-orange-light/30 text-brand-orange",
  closing: "bg-status-ready/10 text-status-ready",
  closed: "bg-muted text-brand-gray-text",
};

function titleCase(value: string): string {
  return value
    .split(/[_\s]+/)
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

export function StageBadge({ stage }: { stage: string }) {
  const style = STAGE_STYLES[stage.toLowerCase()] ?? "bg-secondary text-brand-purple-dark";
  return (
    <Badge variant="secondary" className={cn("border-transparent", style)}>
      {titleCase(stage)}
    </Badge>
  );
}
