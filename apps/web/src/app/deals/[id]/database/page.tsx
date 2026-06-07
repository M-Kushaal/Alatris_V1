"use client";

import { use, useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import type { ColumnDef } from "@tanstack/react-table";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { UploadZone } from "@/components/upload-zone";
import { DatabaseTable } from "@/components/database-table";
import { ItemDrawer } from "@/components/item-drawer";
import { EntityChip, EntityDrawer } from "@/components/entity-drawer";
import { Skeleton } from "@/components/ui/skeleton";
import {
  ItemTypeBadge,
  StatusBadge,
  SubTypeBadge,
} from "@/components/item-badges";
import { fieldValue } from "@/lib/term-sheet";
import { listItems, type ItemOut } from "@/lib/api";

type TabDef = {
  key: string;
  label: string;
  filter: (item: ItemOut) => boolean;
};

const TABS: TabDef[] = [
  { key: "all", label: "All", filter: () => true },
  { key: "email", label: "Emails", filter: (i) => i.item_type === "email" },
  {
    key: "term_sheet",
    label: "Term Sheets",
    filter: (i) => i.sub_type === "term_sheet",
  },
  {
    key: "transcript",
    label: "Transcripts",
    filter: (i) => i.item_type === "transcript",
  },
  {
    key: "document",
    label: "Documents",
    filter: (i) => i.item_type === "document",
  },
];

function formatDate(iso: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? "—"
    : date.toLocaleDateString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
      });
}

function dash(value: string | null) {
  return value ? (
    <span>{value}</span>
  ) : (
    <span className="text-muted-foreground">—</span>
  );
}

// General feed columns (All / Emails / Transcripts / Documents).
const GENERAL_COLUMNS: ColumnDef<ItemOut, unknown>[] = [
  {
    id: "name",
    accessorFn: (row) => row.file_name ?? "",
    header: "Name",
    cell: ({ getValue }) => (
      <span className="truncate font-medium text-foreground">
        {(getValue() as string) || "Untitled"}
      </span>
    ),
    meta: { width: "minmax(0,2.2fr)" },
  },
  {
    id: "type",
    header: "Type",
    enableSorting: false,
    cell: ({ row }) => <ItemTypeBadge itemType={row.original.item_type} />,
    meta: { width: "120px" },
  },
  {
    id: "sub_type",
    header: "Sub-type",
    enableSorting: false,
    cell: ({ row }) => <SubTypeBadge subType={row.original.sub_type} />,
    meta: { width: "130px" },
  },
  {
    id: "data_layer",
    accessorFn: (row) => row.data_layer,
    header: "Layer",
    cell: ({ getValue }) => (
      <span className="capitalize text-muted-foreground">
        {getValue() as string}
      </span>
    ),
    meta: { width: "100px" },
  },
  {
    id: "status",
    header: "Status",
    enableSorting: false,
    cell: ({ row }) => <StatusBadge status={row.original.status} />,
    meta: { width: "120px" },
  },
  {
    id: "parties",
    header: "Parties",
    enableSorting: false,
    cell: ({ row, table }) => {
      const parties = row.original.parties ?? [];
      if (parties.length === 0) {
        return <span className="text-muted-foreground">—</span>;
      }
      return (
        <div className="flex flex-wrap gap-1">
          {parties.slice(0, 3).map((party) => (
            <EntityChip
              key={party.id}
              name={party.name}
              entityType={party.entity_type}
              onClick={() => table.options.meta?.onEntityClick?.(party.id)}
            />
          ))}
          {parties.length > 3 ? (
            <span className="text-xs text-muted-foreground">
              +{parties.length - 3}
            </span>
          ) : null}
        </div>
      );
    },
    meta: { width: "minmax(0,1.6fr)" },
  },
  {
    id: "date",
    accessorFn: (row) => row.item_ts ?? "",
    header: "Date",
    cell: ({ row }) => (
      <span className="tabular-nums text-muted-foreground">
        {formatDate(row.original.item_ts)}
      </span>
    ),
    meta: { width: "130px" },
  },
  {
    id: "chunks",
    accessorFn: (row) => row.chunk_count,
    header: "Chunks",
    cell: ({ getValue }) => (
      <span className="tabular-nums text-muted-foreground">
        {getValue() as number}
      </span>
    ),
    meta: { width: "90px" },
  },
];

// Structured columns for the Term Sheets tab (buyer, price, structure, …).
const TERM_SHEET_COLUMNS: ColumnDef<ItemOut, unknown>[] = [
  {
    id: "buyer",
    accessorFn: (row) => fieldValue(row.extracted_fields, "buyer_name") ?? "",
    header: "Buyer",
    cell: ({ row }) => (
      <span className="truncate font-medium text-foreground">
        {fieldValue(row.original.extracted_fields, "buyer_name") ??
          row.original.file_name ??
          "Term sheet"}
      </span>
    ),
    meta: { width: "minmax(0,1.6fr)" },
  },
  {
    id: "price",
    accessorFn: (row) => fieldValue(row.extracted_fields, "price") ?? "",
    header: "Price",
    cell: ({ row }) => (
      <span className="font-medium tabular-nums text-brand-purple">
        {fieldValue(row.original.extracted_fields, "price") ?? "—"}
      </span>
    ),
    meta: { width: "130px" },
  },
  {
    id: "structure",
    accessorFn: (row) => fieldValue(row.extracted_fields, "structure") ?? "",
    header: "Structure",
    enableSorting: false,
    cell: ({ row }) =>
      dash(fieldValue(row.original.extracted_fields, "structure")),
    meta: { width: "120px" },
  },
  {
    id: "earnout",
    accessorFn: (row) => fieldValue(row.extracted_fields, "earnout") ?? "",
    header: "Earnout",
    enableSorting: false,
    cell: ({ row }) =>
      dash(fieldValue(row.original.extracted_fields, "earnout")),
    meta: { width: "110px" },
  },
  {
    id: "escrow",
    accessorFn: (row) => fieldValue(row.extracted_fields, "escrow") ?? "",
    header: "Escrow",
    enableSorting: false,
    cell: ({ row }) =>
      dash(fieldValue(row.original.extracted_fields, "escrow")),
    meta: { width: "140px" },
  },
  {
    id: "date",
    accessorFn: (row) => row.item_ts ?? "",
    header: "Date",
    cell: ({ row }) => (
      <span className="tabular-nums text-muted-foreground">
        {formatDate(row.original.item_ts)}
      </span>
    ),
    meta: { width: "130px" },
  },
];

export default function DatabasePage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const [tab, setTab] = useState<string>("all");
  const [selected, setSelected] = useState<ItemOut | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [entityId, setEntityId] = useState<string | null>(null);

  const {
    data: items = [],
    isLoading,
    isError,
    error,
  } = useQuery({
    queryKey: ["items", id],
    queryFn: () => listItems(id),
    // Poll while anything is still processing, then stop.
    refetchInterval: (query) => {
      const data = query.state.data as ItemOut[] | undefined;
      return data?.some((item) => item.status === "processing") ? 2000 : false;
    },
  });

  function openItem(item: ItemOut) {
    setSelected(item);
    setDrawerOpen(true);
  }

  const activeTab = useMemo(
    () => TABS.find((definition) => definition.key === tab) ?? TABS[0],
    [tab]
  );
  const tabItems = useMemo(
    () => items.filter(activeTab.filter),
    [items, activeTab]
  );
  const columns = tab === "term_sheet" ? TERM_SHEET_COLUMNS : GENERAL_COLUMNS;

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-6">
      <Link
        href={`/deals/${id}`}
        className="inline-flex w-fit items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to deal
      </Link>

      <div>
        <h2 className="text-2xl font-semibold tracking-tight text-foreground">
          Database
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Everything ingested for this deal, classified into views.
        </p>
      </div>

      <UploadZone dealId={id} />

      {isError ? (
        <div className="rounded-xl border border-status-failed/30 bg-status-failed/5 p-12 text-center text-sm text-status-failed">
          {error instanceof Error
            ? `Could not load items: ${error.message}`
            : "Could not load items."}
        </div>
      ) : (
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList>
            {TABS.map((definition) => {
              const count = items.filter(definition.filter).length;
              return (
                <TabsTrigger key={definition.key} value={definition.key}>
                  {definition.label}
                  <span className="ml-1.5 tabular-nums text-muted-foreground">
                    {count}
                  </span>
                </TabsTrigger>
              );
            })}
          </TabsList>

          <TabsContent value={tab}>
            {isLoading ? (
              <div className="flex flex-col gap-2 rounded-xl border border-border bg-card p-3">
                {Array.from({ length: 8 }).map((_, index) => (
                  <Skeleton key={index} className="h-9 w-full rounded-lg" />
                ))}
              </div>
            ) : (
              <DatabaseTable
                data={tabItems}
                columns={columns}
                onRowClick={openItem}
                onEntityClick={setEntityId}
              />
            )}
          </TabsContent>
        </Tabs>
      )}

      <ItemDrawer
        key={selected?.id ?? "none"}
        item={selected}
        dealId={id}
        open={drawerOpen}
        onOpenChange={setDrawerOpen}
      />

      <EntityDrawer
        entityId={entityId}
        open={entityId !== null}
        onOpenChange={(next) => !next && setEntityId(null)}
      />
    </div>
  );
}
