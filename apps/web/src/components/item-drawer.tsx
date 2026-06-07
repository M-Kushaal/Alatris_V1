"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  ItemTypeBadge,
  StatusBadge,
  SubTypeBadge,
} from "@/components/item-badges";
import {
  itemRawUrl,
  reclassifyItem,
  retryItem,
  type DataLayer,
  type ItemOut,
  type ItemType,
  type SubType,
} from "@/lib/api";
import { TERM_SHEET_FIELDS, fieldValue } from "@/lib/term-sheet";
import { cn } from "@/lib/utils";

const ITEM_TYPES: ItemType[] = ["email", "document", "transcript"];
const SUB_TYPES: SubType[] = [
  "term_sheet",
  "cim",
  "teaser",
  "nda",
  "ioi",
  "loi",
  "model",
  "research",
];
const DATA_LAYERS: DataLayer[] = ["primary", "secondary"];
const NO_SUBTYPE = "__none__";

export function ItemDrawer({
  item,
  dealId,
  open,
  onOpenChange,
}: {
  item: ItemOut | null;
  dealId: string;
  open: boolean;
  onOpenChange: (next: boolean) => void;
}) {
  const queryClient = useQueryClient();
  // Initialised from the item; the parent remounts this via `key={item.id}` when
  // a different item is selected, so the form re-seeds without an effect.
  const [itemType, setItemType] = useState<ItemType>(
    item?.item_type ?? "document"
  );
  const [subType, setSubType] = useState<string>(item?.sub_type ?? NO_SUBTYPE);
  const [dataLayer, setDataLayer] = useState<DataLayer>(
    item?.data_layer ?? "primary"
  );

  const mutation = useMutation({
    mutationFn: () =>
      reclassifyItem(item!.id, {
        item_type: itemType,
        sub_type: subType === NO_SUBTYPE ? undefined : (subType as SubType),
        data_layer: dataLayer,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["items", dealId] });
      void queryClient.invalidateQueries({ queryKey: ["deal", dealId] });
      onOpenChange(false);
    },
  });

  const retry = useMutation({
    mutationFn: () => retryItem(item!.id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["items", dealId] });
      void queryClient.invalidateQueries({ queryKey: ["deal", dealId] });
      onOpenChange(false);
    },
  });

  if (!item) {
    return null;
  }

  const termsheet = item.termsheet ?? {};
  const fields = TERM_SHEET_FIELDS.map((field) => {
    const rich = termsheet[field.key];
    return {
      label: field.label,
      value: rich?.value ?? fieldValue(item.extracted_fields, field.key),
      flagged: Boolean(rich?.flagged),
      sourceQuote: rich?.source_quote ?? null,
    };
  }).filter((field) => field.value !== null);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle className="truncate">
            {item.file_name ?? "Item"}
          </DialogTitle>
          <DialogDescription>
            <span className="flex flex-wrap items-center gap-2 pt-1">
              <ItemTypeBadge itemType={item.item_type} />
              <SubTypeBadge subType={item.sub_type} />
              <StatusBadge status={item.status} />
              <span className="text-xs text-muted-foreground">
                {item.chunk_count} chunk{item.chunk_count === 1 ? "" : "s"} ·{" "}
                {item.data_layer}
              </span>
            </span>
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-col gap-4">
          {item.status === "failed" ? (
            <div className="rounded-lg border border-status-failed/30 bg-status-failed/5 p-3">
              <p className="text-sm font-medium text-status-failed">
                Processing failed
              </p>
              <p className="text-sm text-muted-foreground">
                {item.failure?.reason ?? "Unknown error"}
                {item.failure?.stage ? ` (stage: ${item.failure.stage})` : ""}
              </p>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="mt-2"
                onClick={() => retry.mutate()}
                disabled={retry.isPending}
              >
                {retry.isPending ? "Retrying…" : "Retry"}
              </Button>
            </div>
          ) : null}

          {item.classification_uncertain ? (
            <div className="rounded-lg border border-brand-orange/30 bg-brand-orange/5 p-3 text-sm text-brand-orange">
              Auto-classification was uncertain — please confirm the type below.
            </div>
          ) : null}

          {/* Reclassification */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="flex flex-col gap-1.5">
              <Label>Type</Label>
              <Select
                value={itemType}
                onValueChange={(value) => setItemType(value as ItemType)}
              >
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {ITEM_TYPES.map((value) => (
                    <SelectItem key={value} value={value}>
                      {value}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label>Sub-type</Label>
              <Select
                value={subType}
                onValueChange={(value) => setSubType(value ?? NO_SUBTYPE)}
              >
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={NO_SUBTYPE}>None</SelectItem>
                  {SUB_TYPES.map((value) => (
                    <SelectItem key={value} value={value}>
                      {value}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label>Data layer</Label>
              <Select
                value={dataLayer}
                onValueChange={(value) => setDataLayer(value as DataLayer)}
              >
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {DATA_LAYERS.map((value) => (
                    <SelectItem key={value} value={value}>
                      {value}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          {fields.length > 0 ? (
            <div className="rounded-lg border border-border bg-secondary/40 p-3">
              <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Extracted fields
              </p>
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm">
                {fields.map((field) => (
                  <div key={field.label} className="contents">
                    <dt className="text-muted-foreground">{field.label}</dt>
                    <dd
                      className={cn(
                        "font-medium",
                        field.flagged ? "text-brand-orange" : "text-foreground"
                      )}
                      title={
                        field.flagged
                          ? `Low confidence — verify against source${
                              field.sourceQuote ? `: "${field.sourceQuote}"` : ""
                            }`
                          : undefined
                      }
                    >
                      {field.value}
                      {field.flagged ? " ⚑" : ""}
                    </dd>
                  </div>
                ))}
              </dl>
              <p className="mt-2 text-[0.7rem] text-muted-foreground">
                ⚑ Low-confidence fields — verify against the source.
              </p>
            </div>
          ) : null}

          {/* Source viewer */}
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between">
              <Label>Source</Label>
              <a
                href={itemRawUrl(item.id)}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-xs text-brand-purple hover:underline"
              >
                Open raw <ExternalLink className="h-3 w-3" />
              </a>
            </div>
            <iframe
              title="Source file"
              src={itemRawUrl(item.id)}
              className="h-64 w-full rounded-lg border border-border bg-white"
            />
          </div>

          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              Close
            </Button>
            <Button onClick={() => mutation.mutate()} disabled={mutation.isPending}>
              {mutation.isPending ? "Saving…" : "Save classification"}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
