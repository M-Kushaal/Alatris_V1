"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  reclassifyItem,
  type DataLayer,
  type ItemOut,
  type ItemType,
  type SubType,
} from "@/lib/api";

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

type Edit = { item_type: ItemType; sub_type: string; data_layer: DataLayer };

/**
 * Surfaced right after an upload batch for items the classifier was unsure about
 * (`classification_uncertain`). Lets the user confirm or correct the detected
 * type/sub-type/layer in one pass before they trust the database view.
 */
export function ClassificationConfirmDialog({
  items,
  dealId,
  open,
  onOpenChange,
}: {
  items: ItemOut[];
  dealId: string;
  open: boolean;
  onOpenChange: (next: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const uncertain = items.filter((item) => item.classification_uncertain);

  const [edits, setEdits] = useState<Record<string, Edit>>(() =>
    Object.fromEntries(
      uncertain.map((item) => [
        item.id,
        {
          item_type: item.item_type,
          sub_type: item.sub_type ?? NO_SUBTYPE,
          data_layer: item.data_layer,
        },
      ])
    )
  );

  const confirm = useMutation({
    mutationFn: async () => {
      await Promise.all(
        uncertain.map((item) => {
          const edit = edits[item.id];
          return reclassifyItem(item.id, {
            item_type: edit.item_type,
            sub_type:
              edit.sub_type === NO_SUBTYPE ? undefined : (edit.sub_type as SubType),
            data_layer: edit.data_layer,
          });
        })
      );
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["items", dealId] });
      void queryClient.invalidateQueries({ queryKey: ["deal", dealId] });
      onOpenChange(false);
    },
  });

  if (uncertain.length === 0) {
    return null;
  }

  function patch(id: string, partial: Partial<Edit>) {
    setEdits((prev) => ({ ...prev, [id]: { ...prev[id], ...partial } }));
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Confirm classification</DialogTitle>
          <DialogDescription>
            We weren&apos;t fully confident about {uncertain.length} file
            {uncertain.length === 1 ? "" : "s"}. Confirm or correct{" "}
            {uncertain.length === 1 ? "it" : "them"} below.
          </DialogDescription>
        </DialogHeader>

        <div className="flex max-h-[60vh] flex-col gap-3 overflow-y-auto">
          {uncertain.map((item) => {
            const edit = edits[item.id];
            return (
              <div
                key={item.id}
                className="rounded-lg border border-border bg-secondary/40 p-3"
              >
                <p className="mb-2 truncate text-sm font-medium text-foreground">
                  {item.file_name ?? "Untitled"}
                </p>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <Select
                    value={edit.item_type}
                    onValueChange={(value) =>
                      patch(item.id, { item_type: value as ItemType })
                    }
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
                  <Select
                    value={edit.sub_type}
                    onValueChange={(value) =>
                      patch(item.id, { sub_type: value ?? NO_SUBTYPE })
                    }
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
                  <Select
                    value={edit.data_layer}
                    onValueChange={(value) =>
                      patch(item.id, { data_layer: value as DataLayer })
                    }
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
            );
          })}
        </div>

        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Decide later
          </Button>
          <Button onClick={() => confirm.mutate()} disabled={confirm.isPending}>
            {confirm.isPending ? "Saving…" : "Confirm all"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
