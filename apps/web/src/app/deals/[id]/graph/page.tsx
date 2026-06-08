"use client";

import { use, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Network, WifiOff } from "lucide-react";

import { CytoscapeGraph } from "@/components/cytoscape-graph";
import { DealDashboardNav } from "@/components/deal-dashboard-nav";
import { EntityDrawer } from "@/components/entity-drawer";
import { Skeleton } from "@/components/ui/skeleton";
import { getDealGraph } from "@/lib/api";

export default function GraphPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const [activeEntity, setActiveEntity] = useState<string | null>(null);

  const { data, isLoading, isError } = useQuery({
    queryKey: ["graph", id],
    queryFn: () => getDealGraph(id),
  });

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <DealDashboardNav dealId={id} active="graph" />

      <div>
        <h2 className="flex items-center gap-2 text-2xl font-semibold tracking-tight text-foreground">
          <Network className="h-6 w-6 text-brand-purple" />
          Relationship graph
        </h2>
        <p className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted-foreground">
          <span>People, companies, and the deal, within two hops.</span>
          <Legend color="bg-brand-purple" label="Person" />
          <Legend color="bg-brand-purple-dark" label="Company" />
          <Legend color="bg-brand-orange" label="Deal" />
        </p>
      </div>

      {isLoading ? (
        <Skeleton className="h-[60vh] w-full rounded-xl" />
      ) : isError || !data || !data.available ? (
        <DegradedState />
      ) : data.nodes.length === 0 ? (
        <div className="flex h-[60vh] flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-border bg-card text-center">
          <Network className="h-8 w-8 text-muted-foreground" />
          <p className="text-sm font-medium text-foreground">No relationships yet</p>
          <p className="max-w-sm text-sm text-muted-foreground">
            As entities are resolved across this deal&apos;s documents, their
            connections will appear here.
          </p>
        </div>
      ) : (
        <>
          {data.truncated ? (
            <p className="text-xs text-muted-foreground">
              Showing the {data.node_count} most-connected entities.
            </p>
          ) : null}
          <CytoscapeGraph graph={data} onNodeClick={setActiveEntity} />
        </>
      )}

      <EntityDrawer
        entityId={activeEntity}
        open={activeEntity !== null}
        onOpenChange={(next) => {
          if (!next) setActiveEntity(null);
        }}
      />
    </div>
  );
}

function Legend({ color, label }: { color: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={`h-2.5 w-2.5 rounded-full ${color}`} />
      {label}
    </span>
  );
}

function DegradedState() {
  return (
    <div className="flex h-[60vh] flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-border bg-card text-center">
      <WifiOff className="h-8 w-8 text-muted-foreground" />
      <p className="text-sm font-medium text-foreground">
        Relationship view temporarily unavailable
      </p>
      <p className="max-w-sm text-sm text-muted-foreground">
        The graph service (Neo4j) is not connected. Everything else on the deal
        continues to work — reconnect the graph service to see relationships.
      </p>
    </div>
  );
}
