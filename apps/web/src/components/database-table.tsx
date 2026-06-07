"use client";

import { useRef, useState } from "react";
import { ChevronDown, ChevronsUpDown, ChevronUp } from "lucide-react";
import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type RowData,
  type SortingState,
} from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";

import { cn } from "@/lib/utils";
import type { ItemOut } from "@/lib/api";

// Per-column grid track width (CSS grid template value).
declare module "@tanstack/react-table" {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface ColumnMeta<TData extends RowData, TValue> {
    width?: string;
  }
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface TableMeta<TData extends RowData> {
    onEntityClick?: (entityId: string) => void;
  }
}

const ROW_HEIGHT = 48;

/**
 * Virtualised TanStack table for the database view. Only the visible rows are
 * rendered (windowed), so thousands of ingested items stay smooth. Columns are
 * supplied by the caller so the same component renders both the general feed and
 * the structured Term Sheets view.
 */
export function DatabaseTable({
  data,
  columns,
  onRowClick,
  onEntityClick,
}: {
  data: ItemOut[];
  columns: ColumnDef<ItemOut, unknown>[];
  onRowClick: (item: ItemOut) => void;
  onEntityClick?: (entityId: string) => void;
}) {
  const [sorting, setSorting] = useState<SortingState>([]);
  const parentRef = useRef<HTMLDivElement>(null);

  const table = useReactTable({
    data,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    meta: { onEntityClick },
  });

  const rows = table.getRowModel().rows;
  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 12,
  });

  const template = table
    .getVisibleLeafColumns()
    .map((column) => column.columnDef.meta?.width ?? "minmax(0,1fr)")
    .join(" ");

  return (
    <div
      ref={parentRef}
      className="max-h-[65vh] overflow-auto rounded-xl border border-border bg-card"
    >
      <div className="min-w-[680px]">
        {/* Header */}
        <div
          className="sticky top-0 z-10 grid border-b border-border bg-secondary/70 backdrop-blur"
          style={{ gridTemplateColumns: template }}
        >
          {table.getFlatHeaders().map((header) => {
            const canSort = header.column.getCanSort();
            const sorted = header.column.getIsSorted();
            return (
              <button
                key={header.id}
                type="button"
                disabled={!canSort}
                onClick={header.column.getToggleSortingHandler()}
                className={cn(
                  "flex items-center gap-1 px-3 py-2.5 text-left text-xs font-semibold uppercase tracking-wide text-muted-foreground",
                  canSort && "hover:text-foreground"
                )}
              >
                {flexRender(header.column.columnDef.header, header.getContext())}
                {canSort ? (
                  sorted === "asc" ? (
                    <ChevronUp className="h-3.5 w-3.5" />
                  ) : sorted === "desc" ? (
                    <ChevronDown className="h-3.5 w-3.5" />
                  ) : (
                    <ChevronsUpDown className="h-3.5 w-3.5 opacity-40" />
                  )
                ) : null}
              </button>
            );
          })}
        </div>

        {/* Body */}
        {rows.length === 0 ? (
          <div className="p-12 text-center text-sm text-muted-foreground">
            No items in this view yet. Upload files to get started.
          </div>
        ) : (
          <div style={{ height: virtualizer.getTotalSize(), position: "relative" }}>
            {virtualizer.getVirtualItems().map((virtualRow) => {
              const row = rows[virtualRow.index];
              return (
                <div
                  key={row.id}
                  onClick={() => onRowClick(row.original)}
                  className="absolute left-0 top-0 grid w-full cursor-pointer items-center border-b border-border transition-colors hover:bg-secondary/40"
                  style={{
                    gridTemplateColumns: template,
                    height: `${ROW_HEIGHT}px`,
                    transform: `translateY(${virtualRow.start}px)`,
                  }}
                >
                  {row.getVisibleCells().map((cell) => (
                    <div
                      key={cell.id}
                      className="truncate px-3 text-sm text-foreground"
                    >
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </div>
                  ))}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
