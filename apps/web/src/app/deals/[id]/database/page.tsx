"use client";

import { use, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { UploadZone } from "@/components/upload-zone";
import { ItemCard } from "@/components/item-card";
import { ItemDrawer } from "@/components/item-drawer";
import { Skeleton } from "@/components/ui/skeleton";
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

export default function DatabasePage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const [tab, setTab] = useState<string>("all");
  const [selected, setSelected] = useState<ItemOut | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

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

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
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

          {TABS.map((definition) => {
            const tabItems = items.filter(definition.filter);
            return (
              <TabsContent key={definition.key} value={definition.key}>
                {isLoading ? (
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                    {Array.from({ length: 6 }).map((_, index) => (
                      <div key={index} className="surface flex flex-col gap-3 p-4">
                        <div className="flex items-center justify-between">
                          <Skeleton className="h-9 w-9 rounded-lg" />
                          <Skeleton className="h-5 w-16 rounded-full" />
                        </div>
                        <Skeleton className="h-4 w-32" />
                        <Skeleton className="h-12 w-full rounded-lg" />
                      </div>
                    ))}
                  </div>
                ) : tabItems.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-border bg-card p-12 text-center text-sm text-muted-foreground">
                    No items in this view yet. Upload files to get started.
                  </div>
                ) : (
                  <div className="animate-rise-in grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                    {tabItems.map((item) => (
                      <ItemCard key={item.id} item={item} onClick={openItem} />
                    ))}
                  </div>
                )}
              </TabsContent>
            );
          })}
        </Tabs>
      )}

      <ItemDrawer
        key={selected?.id ?? "none"}
        item={selected}
        dealId={id}
        open={drawerOpen}
        onOpenChange={setDrawerOpen}
      />
    </div>
  );
}
