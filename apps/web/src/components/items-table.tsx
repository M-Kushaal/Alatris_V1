"use client";

import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  ItemTypeBadge,
  StatusBadge,
  SubTypeBadge,
} from "@/components/item-badges";
import type { ItemOut } from "@/lib/api";

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "—";
  }
  return date.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export function ItemsTable({
  items,
  onSelect,
}: {
  items: ItemOut[];
  onSelect: (item: ItemOut) => void;
}) {
  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card">
      <Table>
        <TableHeader>
          <TableRow className="bg-secondary/60">
            {["File", "Type", "Sub-type", "Status", "Chunks", "Uploaded"].map(
              (head) => (
                <TableHead
                  key={head}
                  className="text-xs font-medium uppercase tracking-wide text-muted-foreground"
                >
                  {head}
                </TableHead>
              )
            )}
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.length ? (
            items.map((item) => (
              <TableRow
                key={item.id}
                onClick={() => onSelect(item)}
                className="cursor-pointer hover:bg-secondary/40"
              >
                <TableCell className="py-3 font-medium text-foreground">
                  {item.file_name ?? "Untitled"}
                </TableCell>
                <TableCell className="py-3">
                  <ItemTypeBadge itemType={item.item_type} />
                </TableCell>
                <TableCell className="py-3">
                  <SubTypeBadge subType={item.sub_type} />
                </TableCell>
                <TableCell className="py-3">
                  <StatusBadge status={item.status} />
                </TableCell>
                <TableCell className="py-3 tabular-nums text-muted-foreground">
                  {item.chunk_count}
                </TableCell>
                <TableCell className="py-3 text-muted-foreground">
                  {formatDate(item.created_at)}
                </TableCell>
              </TableRow>
            ))
          ) : (
            <TableRow>
              <TableCell
                colSpan={6}
                className="h-24 text-center text-muted-foreground"
              >
                No items in this view yet. Upload files to get started.
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
    </div>
  );
}
