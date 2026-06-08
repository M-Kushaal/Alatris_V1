"use client";

import { useEffect, useRef } from "react";
import type { Core, ElementDefinition } from "cytoscape";

import type { DealGraph } from "@/lib/api";

// Brand palette tokens resolved to concrete colours for the canvas (Cytoscape
// renders to <canvas>, so it cannot read CSS custom properties directly).
const COLORS = {
  person: "#7c5cff", // brand-purple
  company: "#4c34c4", // brand-purple-dark
  deal: "#ff8a3d", // brand-orange
  edge: "#d4d4d8",
  label: "#3f3f46",
};

export function CytoscapeGraph({
  graph,
  onNodeClick,
}: {
  graph: DealGraph;
  onNodeClick: (id: string) => void;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const onClickRef = useRef(onNodeClick);

  useEffect(() => {
    onClickRef.current = onNodeClick;
  }, [onNodeClick]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    let cy: Core | null = null;
    let cancelled = false;

    void import("cytoscape").then(({ default: cytoscape }) => {
      if (cancelled || !container) return;
      const elements: ElementDefinition[] = [
        ...graph.nodes.map((n) => ({ data: n.data })),
        ...graph.edges.map((e) => ({ data: e.data })),
      ];
      cy = cytoscape({
        container,
        elements,
        style: [
          {
            selector: "node",
            style: {
              "background-color": (ele: cytoscape.NodeSingular) =>
                COLORS[ele.data("type") as keyof typeof COLORS] ?? COLORS.person,
              label: "data(label)",
              color: COLORS.label,
              "font-size": "10px",
              "text-valign": "bottom",
              "text-margin-y": 4,
              width: 26,
              height: 26,
            },
          },
          {
            selector: "edge",
            style: {
              "line-color": COLORS.edge,
              width: (ele: cytoscape.EdgeSingular) =>
                Math.min(8, 1 + Number(ele.data("weight") ?? 1)),
              "curve-style": "bezier",
              opacity: 0.7,
            },
          },
        ],
        layout: { name: "cose", animate: false, padding: 30 },
        minZoom: 0.2,
        maxZoom: 2.5,
      });
      cy.on("tap", "node", (evt) => {
        onClickRef.current(evt.target.id());
      });
      // Freeze the layout once settled so the view is stable.
      cy.nodes().lock();
    });

    return () => {
      cancelled = true;
      cy?.destroy();
    };
  }, [graph]);

  return (
    <div
      ref={containerRef}
      className="h-[60vh] w-full rounded-xl border border-border bg-card"
    />
  );
}
