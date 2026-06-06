"use client";

import Link from "next/link";
import {
  flexRender,
  getCoreRowModel,
  useReactTable,
  type ColumnDef,
} from "@tanstack/react-table";

import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { StageBadge } from "@/components/stage-badge";
import type { DealOut } from "@/lib/api";

function formatLastActivity(value: string | null): string {
  if (!value) {
    return "No activity yet";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "No activity yet";
  }
  return date.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

const columns: ColumnDef<DealOut>[] = [
  {
    accessorKey: "codename",
    header: "Codename",
    cell: ({ row }) => (
      <Link
        href={`/deals/${row.original.id}`}
        className="font-medium text-brand-purple hover:underline"
      >
        {row.original.codename}
      </Link>
    ),
  },
  {
    accessorKey: "stage",
    header: "Stage",
    cell: ({ row }) => <StageBadge stage={row.original.stage} />,
  },
  {
    accessorKey: "item_count",
    header: "Items",
    cell: ({ row }) => (
      <span className="tabular-nums text-foreground">
        {row.original.item_count}
      </span>
    ),
  },
  {
    accessorKey: "last_activity_at",
    header: "Last activity",
    cell: ({ row }) => (
      <span className="text-muted-foreground">
        {formatLastActivity(row.original.last_activity_at)}
      </span>
    ),
  },
];

export function DealsTable({ deals }: { deals: DealOut[] }) {
  // TanStack Table returns non-memoizable functions; React Compiler is told to
  // skip memoizing this hook's result, which is safe for our read-only table.
  // eslint-disable-next-line react-hooks/incompatible-library
  const table = useReactTable({
    data: deals,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card">
      <Table>
        <TableHeader>
          {table.getHeaderGroups().map((headerGroup) => (
            <TableRow key={headerGroup.id} className="bg-secondary/60">
              {headerGroup.headers.map((header) => (
                <TableHead
                  key={header.id}
                  className="text-xs font-medium uppercase tracking-wide text-muted-foreground"
                >
                  {header.isPlaceholder
                    ? null
                    : flexRender(
                        header.column.columnDef.header,
                        header.getContext()
                      )}
                </TableHead>
              ))}
            </TableRow>
          ))}
        </TableHeader>
        <TableBody>
          {table.getRowModel().rows.length ? (
            table.getRowModel().rows.map((row) => (
              <TableRow key={row.id} className="hover:bg-secondary/40">
                {row.getVisibleCells().map((cell) => (
                  <TableCell key={cell.id} className="py-3">
                    {flexRender(
                      cell.column.columnDef.cell,
                      cell.getContext()
                    )}
                  </TableCell>
                ))}
              </TableRow>
            ))
          ) : (
            <TableRow>
              <TableCell
                colSpan={columns.length}
                className="h-24 text-center text-muted-foreground"
              >
                No deals yet. Create your first deal to get started.
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
    </div>
  );
}
