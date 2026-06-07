"use client";

import { useQuery } from "@tanstack/react-query";
import { Building2, User } from "lucide-react";

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Badge } from "@/components/ui/badge";
import { ItemTypeBadge, StatusBadge } from "@/components/item-badges";
import { getEntity, getEntityItems } from "@/lib/api";
import { cn } from "@/lib/utils";

export function EntityDrawer({
  entityId,
  open,
  onOpenChange,
}: {
  entityId: string | null;
  open: boolean;
  onOpenChange: (next: boolean) => void;
}) {
  const { data: entity } = useQuery({
    queryKey: ["entity", entityId],
    queryFn: () => getEntity(entityId!),
    enabled: entityId !== null && open,
  });
  const { data: items = [] } = useQuery({
    queryKey: ["entity-items", entityId],
    queryFn: () => getEntityItems(entityId!),
    enabled: entityId !== null && open,
  });

  const Icon = entity?.entity_type === "company" ? Building2 : User;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Icon className="h-4 w-4 text-brand-purple" />
            {entity?.name ?? "Entity"}
          </DialogTitle>
          <DialogDescription>
            <span className="flex flex-wrap items-center gap-2 pt-1">
              <Badge variant="secondary" className="border-transparent capitalize">
                {entity?.entity_type ?? "—"}
              </Badge>
              <Badge
                variant="secondary"
                className={cn(
                  "border-transparent capitalize",
                  entity?.status === "confirmed"
                    ? "bg-status-ready/10 text-status-ready"
                    : "bg-brand-orange/10 text-brand-orange"
                )}
              >
                {entity?.status ?? "—"}
              </Badge>
            </span>
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-col gap-4">
          {entity?.aliases.length ? (
            <div>
              <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Known as
              </p>
              <div className="flex flex-wrap gap-1.5">
                {entity.aliases.map((alias) => (
                  <span
                    key={alias}
                    className="rounded-full border border-border bg-secondary/60 px-2 py-0.5 text-xs text-foreground"
                  >
                    {alias}
                  </span>
                ))}
              </div>
            </div>
          ) : null}

          <div>
            <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
              Linked items ({items.length})
            </p>
            <div className="flex max-h-72 flex-col gap-1.5 overflow-y-auto">
              {items.length === 0 ? (
                <p className="text-sm text-muted-foreground">No linked items.</p>
              ) : (
                items.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-border bg-card px-3 py-2"
                  >
                    <span className="truncate text-sm text-foreground">
                      {item.file_name ?? "Untitled"}
                    </span>
                    <span className="flex shrink-0 items-center gap-1.5">
                      <ItemTypeBadge itemType={item.item_type} />
                      <StatusBadge status={item.status} />
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function EntityChip({
  name,
  entityType,
  onClick,
}: {
  name: string;
  entityType: string;
  onClick: () => void;
}) {
  const Icon = entityType === "company" ? Building2 : User;
  return (
    <button
      type="button"
      onClick={(event) => {
        event.stopPropagation();
        onClick();
      }}
      className="inline-flex max-w-full items-center gap-1 rounded-full border border-border bg-secondary/60 px-2 py-0.5 text-xs text-foreground hover:bg-secondary"
    >
      <Icon className="h-3 w-3 shrink-0 text-brand-purple" />
      <span className="truncate">{name}</span>
    </button>
  );
}
