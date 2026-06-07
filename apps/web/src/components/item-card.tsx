"use client";

import { FileText, Mail, Mic } from "lucide-react";

import { StatusBadge, SubTypeBadge } from "@/components/item-badges";
import { fieldValue } from "@/lib/term-sheet";
import { cn } from "@/lib/utils";
import type { ItemOut, ItemType } from "@/lib/api";

const TYPE_META: Record<ItemType, { icon: typeof FileText; accent: string }> = {
  email: { icon: Mail, accent: "bg-brand-purple-light" },
  document: { icon: FileText, accent: "bg-brand-purple" },
  transcript: { icon: Mic, accent: "bg-brand-orange" },
};

export function ItemCard({
  item,
  onClick,
}: {
  item: ItemOut;
  onClick: (item: ItemOut) => void;
}) {
  const meta = TYPE_META[item.item_type];
  const Icon = meta.icon;
  const buyer = fieldValue(item.extracted_fields, "buyer_name");
  const price = fieldValue(item.extracted_fields, "price");

  return (
    <button
      type="button"
      onClick={() => onClick(item)}
      className="group surface-interactive flex flex-col gap-3 p-4 text-left"
    >
      <div className="flex items-start justify-between gap-2">
        <div
          className={cn(
            "flex h-9 w-9 items-center justify-center rounded-lg text-white",
            meta.accent
          )}
        >
          <Icon className="h-4 w-4" aria-hidden="true" />
        </div>
        <StatusBadge status={item.status} />
      </div>

      <div className="min-w-0">
        <p className="truncate text-sm font-medium text-foreground">
          {item.file_name ?? "Untitled"}
        </p>
        <div className="mt-1.5">
          <SubTypeBadge subType={item.sub_type} />
        </div>
      </div>

      {buyer || price ? (
        <div className="flex flex-col gap-0.5 rounded-lg bg-secondary/50 p-2 text-xs">
          {buyer ? (
            <div className="flex justify-between gap-2">
              <span className="text-muted-foreground">Buyer</span>
              <span className="truncate font-medium text-foreground">
                {buyer}
              </span>
            </div>
          ) : null}
          {price ? (
            <div className="flex justify-between gap-2">
              <span className="text-muted-foreground">Price</span>
              <span className="font-medium tabular-nums text-brand-purple">
                {price}
              </span>
            </div>
          ) : null}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">
          {item.chunk_count} chunk{item.chunk_count === 1 ? "" : "s"}
        </p>
      )}
    </button>
  );
}
