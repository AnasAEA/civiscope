"use client";

import { ExternalLink, Eye, List, Network } from "lucide-react";
import { useState } from "react";

import { StatusBadge } from "@/components/ui/status-badge";
import type {
  EvidenceGraphModel,
  GraphEdge,
  GraphEdgeKind,
  GraphNode,
} from "../../lib/investigation-view-model";

const EDGE_STYLE: Record<
  GraphEdgeKind,
  { label: string; stroke: string; dash?: string; badgeClass: string; note: string }
> = {
  observed_hyperlink: {
    label: "Observed hyperlink",
    stroke: "#067a70",
    badgeClass: "border-teal-600/35 bg-teal-50 text-teal-900",
    note: "Direct link recorded in a collected page. Source independence and corroboration require separate evidence.",
  },
  observed_shared_text: {
    label: "Shared wording",
    stroke: "#4f46e5",
    badgeClass: "border-indigo-600/35 bg-indigo-50 text-indigo-900",
    note: "Exact repeated passage observed across stored copies.",
  },
  model_suggestion: {
    label: "Model suggestion",
    stroke: "#64748b",
    dash: "6 5",
    badgeClass: "border-slate-500/40 bg-slate-100 text-slate-800 border-dashed",
    note: "Automated reading suggestion — never corroboration.",
  },
  evidence_gap: {
    label: "Open evidence gap",
    stroke: "#b45309",
    dash: "2 4",
    badgeClass: "border-amber-600/40 bg-amber-50 text-amber-900",
    note: "Claim or missing source awaiting primary evidence.",
  },
};

function nodeColors(kind: GraphNode["kind"], selected: boolean) {
  if (kind === "seed") {
    return {
      fill: selected ? "#04201e" : "#e6f8f6",
      stroke: "#067a70",
      text: selected ? "#ffffff" : "#04201e",
      sub: selected ? "#9ff6ee" : "#0a6b63",
    };
  }
  if (kind === "gap") {
    return {
      fill: selected ? "#78350f" : "#fffbeb",
      stroke: "#b45309",
      text: selected ? "#ffffff" : "#78350f",
      sub: selected ? "#fde68a" : "#92400e",
    };
  }
  if (kind === "unreachable") {
    return {
      fill: selected ? "#334155" : "#f8fafc",
      stroke: "#94a3b8",
      text: selected ? "#ffffff" : "#334155",
      sub: selected ? "#cbd5e1" : "#64748b",
    };
  }
  return {
    fill: selected ? "#0b0d10" : "#ffffff",
    stroke: selected ? "#067a70" : "#cbd5e1",
    text: selected ? "#ffffff" : "#0b0d10",
    sub: selected ? "#cbd5e1" : "#565c64",
  };
}

export function EvidenceGraph({
  graph,
  canContribute,
  onOpenArtifact,
  onContributeRequest,
}: {
  graph: EvidenceGraphModel;
  canContribute: boolean;
  onOpenArtifact: (versionId: string) => void;
  onContributeRequest: (requestId: string) => void;
}) {
  const [viewMode, setViewMode] = useState<"graph" | "list">("graph");
  const [selectedId, setSelectedId] = useState<string | null>(graph.nodes[0]?.id ?? null);
  const [enabledEdges, setEnabledEdges] = useState<Record<GraphEdgeKind, boolean>>({
    observed_hyperlink: true,
    observed_shared_text: true,
    model_suggestion: true,
    evidence_gap: true,
  });

  const nodeById = new Map(graph.nodes.map((n) => [n.id, n]));
  const selectedNode = (selectedId && nodeById.get(selectedId)) || graph.nodes[0] || null;
  const visibleEdges = graph.edges.filter((e) => enabledEdges[e.kind]);
  const edgesForNode = (id: string) => visibleEdges.filter((edge) => edge.from === id || edge.to === id);
  const selectedEdges = selectedNode ? edgesForNode(selectedNode.id) : [];

  function describeEdge(edge: GraphEdge) {
    return `${edge.label} · ${nodeById.get(edge.from)?.label} → ${nodeById.get(edge.to)?.label}`;
  }

  function toggleEdge(kind: GraphEdgeKind) {
    setEnabledEdges((prev) => ({ ...prev, [kind]: !prev[kind] }));
  }

  return (
    <section
      className="rounded-2xl border border-line bg-card p-5 shadow-xs space-y-4"
      aria-labelledby="evidence-graph-heading"
      data-section="evidence-graph"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <p className="text-[12px] font-semibold uppercase tracking-[0.1em] text-accent-deep">
            Interactive evidence map
          </p>
          <h2 id="evidence-graph-heading" className="text-[20px] font-semibold text-fg">
            Sources, observed connections &amp; open evidence gaps
          </h2>
          <p className="max-w-[66ch] text-[14px] text-fg-2">
            Select a node to inspect its discovery and connections. Source independence and corroboration
            require separate evidence.
          </p>
        </div>

        <div className="inline-flex rounded-lg border border-line bg-muted/60 p-0.5" role="group" aria-label="Graph view mode">
          <button
            type="button"
            aria-pressed={viewMode === "graph"}
            onClick={() => setViewMode("graph")}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] font-medium transition-colors ${
              viewMode === "graph" ? "bg-card text-fg shadow-xs" : "text-fg-2 hover:text-fg"
            }`}
          >
            <Network aria-hidden className="size-3.5" />
            Graph
          </button>
          <button
            type="button"
            aria-pressed={viewMode === "list"}
            onClick={() => setViewMode("list")}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] font-medium transition-colors ${
              viewMode === "list" ? "bg-card text-fg shadow-xs" : "text-fg-2 hover:text-fg"
            }`}
          >
            <List aria-hidden className="size-3.5" />
            Accessible list
          </button>
        </div>
      </div>

      {/* Explicit edge type legend & filters */}
      <div className="flex flex-wrap items-center gap-2" aria-label="Edge type filters">
        {(Object.keys(EDGE_STYLE) as GraphEdgeKind[]).map((kind) => {
          const meta = EDGE_STYLE[kind];
          const count = graph.countsByEdgeKind[kind];
          const active = enabledEdges[kind];
          return (
            <button
              key={kind}
              type="button"
              aria-pressed={active}
              onClick={() => toggleEdge(kind)}
              className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-[12.5px] font-medium transition-opacity ${
                meta.badgeClass
              } ${active ? "opacity-100" : "opacity-45"}`}
              title={meta.note}
            >
              <svg width="20" height="6" viewBox="0 0 20 6" aria-hidden>
                <line
                  x1="0"
                  y1="3"
                  x2="20"
                  y2="3"
                  stroke={meta.stroke}
                  strokeWidth="2.5"
                  strokeDasharray={meta.dash}
                />
              </svg>
              <span>
                {meta.label} ({count})
              </span>
            </button>
          );
        })}
      </div>

      {viewMode === "graph" ? (
        <div className="grid gap-4 lg:grid-cols-12">
          <div className="overflow-x-auto rounded-xl border border-line bg-surface/70 p-2 lg:col-span-8">
            <svg
              viewBox={`0 0 ${graph.width} ${graph.height}`}
              className="h-auto w-full min-w-[540px]"
              role="group"
              aria-label="Evidence graph of the submitted article, source fetches, and open evidence gaps"
            >
              {/* Column headers */}
              <text x="130" y="24" textAnchor="middle" fill="#60666f" fontSize="12" fontWeight="600">
                SUBMITTED ARTICLE
              </text>
              <text x="460" y="24" textAnchor="middle" fill="#60666f" fontSize="12" fontWeight="600">
                SOURCES &amp; FAILED FETCHES
              </text>
              <text x="790" y="24" textAnchor="middle" fill="#60666f" fontSize="12" fontWeight="600">
                PRIORITIZED EVIDENCE GAPS
              </text>

              {/* Edges */}
              {visibleEdges.map((edge) => {
                const from = nodeById.get(edge.from);
                const to = nodeById.get(edge.to);
                if (!from || !to) return null;
                const style = EDGE_STYLE[edge.kind];
                const isRelated =
                  selectedNode && (edge.from === selectedNode.id || edge.to === selectedNode.id);
                const sameColumn = from.column === to.column;
                const x1 = from.x + (from.x < to.x ? 105 : -105);
                const y1 = from.y;
                const x2 = to.x + (from.x > to.x ? 105 : -105);
                const y2 = to.y;
                const midX = sameColumn ? x1 - 62 : (x1 + x2) / 2;
                return (
                  <path
                    key={edge.id}
                    data-edge-kind={edge.kind}
                    d={`M ${x1} ${y1} C ${midX} ${y1}, ${midX} ${y2}, ${x2} ${y2}`}
                    fill="none"
                    stroke={style.stroke}
                    strokeWidth={isRelated ? 2.6 : 1.75}
                    strokeOpacity={isRelated ? 0.95 : 0.45}
                    strokeDasharray={style.dash}
                  >
                    <title>{describeEdge(edge)}. {edge.detail}</title>
                  </path>
                );
              })}

              {/* Nodes */}
              {graph.nodes.map((node) => {
                const selected = selectedNode?.id === node.id;
                const colors = nodeColors(node.kind, selected);
                return (
                  <g
                    key={node.id}
                    transform={`translate(${node.x - 105}, ${node.y - 30})`}
                    role="button"
                    tabIndex={0}
                    data-node-id={node.id}
                    aria-label={`${node.label}, ${node.sublabel}`}
                    aria-pressed={selected}
                    onClick={() => setSelectedId(node.id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelectedId(node.id);
                      }
                    }}
                    style={{ cursor: "pointer" }}
                  >
                    <rect
                      width="210"
                      height="60"
                      rx="10"
                      fill={colors.fill}
                      stroke={colors.stroke}
                      strokeWidth={selected ? 2.5 : 1.4}
                      strokeDasharray={node.kind === "unreachable" ? "4 3" : undefined}
                    />
                    {/* Whole text in the DOM, shortened by CSS: the accessible name must contain what
                        is visible (axe label-content-name-mismatch). Colour comes from the SVG color
                        attribute because the hosted CSP blocks inline style attributes. */}
                    <foreignObject x="12" y="9" width="186" height="22" color={colors.text}>
                      <div className="truncate text-[12.5px] font-semibold leading-[22px]">{node.label}</div>
                    </foreignObject>
                    {/* Word break for text extraction (axe joins child text without one). */}{" "}
                    <foreignObject x="12" y="31" width="186" height="20" color={colors.sub}>
                      <div className="truncate text-[11px] leading-[20px]">{node.sublabel}</div>
                    </foreignObject>
                  </g>
                );
              })}
            </svg>
          </div>

          {/* Node Inspector */}
          <aside
            className="flex flex-col justify-between gap-4 rounded-xl border border-line bg-surface/50 p-4 lg:col-span-4"
            aria-label="Selected graph node details"
            data-section="graph-inspector"
          >
            {selectedNode ? (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center gap-1.5">
                  <StatusBadge
                    label={
                      selectedNode.kind === "seed"
                        ? "Submitted article"
                        : selectedNode.kind === "gap"
                          ? "Open evidence gap"
                          : selectedNode.kind === "unreachable"
                            ? "Fetch failed"
                            : "Collected source"
                    }
                    tone={
                      selectedNode.kind === "seed"
                        ? "ok"
                        : selectedNode.kind === "gap"
                          ? "warn"
                          : "info"
                    }
                  />
                  {selectedNode.isLikelyLegalRef ? (
                    <StatusBadge label="Legal reference" tone="neutral" />
                  ) : null}
                </div>
                <h3 className="text-[16px] font-semibold leading-snug text-fg">{selectedNode.label}</h3>
                {selectedNode.kind === "unreachable" || selectedNode.discoveryMethod === "search_index" ? (
                  <p className="text-[13.5px] text-fg-2">{selectedNode.sublabel}</p>
                ) : selectedNode.publisher ? (
                  <p className="text-[13.5px] text-fg-2">
                    Publisher: <code>{selectedNode.publisher}</code>
                  </p>
                ) : null}
                {selectedNode.url ? (
                  <p className="break-all text-[12.5px] text-fg-3">
                    <code>{selectedNode.url}</code>
                  </p>
                ) : null}

                <div className="space-y-1.5 border-t border-line pt-3">
                  <p className="text-[12.5px] font-semibold uppercase tracking-[0.06em] text-fg-3">
                    Connected edges ({selectedEdges.length})
                  </p>
                  {selectedEdges.length === 0 ? (
                    <p className="text-[13px] text-fg-3">No visible edges with current filters.</p>
                  ) : (
                    <ul className="space-y-1.5 text-[13px] text-fg-2">
                      {selectedEdges.map((edge) => (
                        <li key={edge.id} className="rounded-md border border-line bg-card px-2.5 py-1.5">
                          {describeEdge(edge)}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="flex flex-wrap gap-2 pt-2">
                  {selectedNode.versionId ? (
                    <button
                      type="button"
                      className="button-secondary inline-flex items-center gap-1.5"
                      onClick={() => onOpenArtifact(selectedNode.versionId!)}
                    >
                      <Eye aria-hidden className="size-3.5" />
                      Read saved copy
                    </button>
                  ) : null}
                  {selectedNode.requestId && canContribute ? (
                    <button
                      type="button"
                      className="button-primary"
                      onClick={() => onContributeRequest(selectedNode.requestId!)}
                    >
                      Submit primary source
                    </button>
                  ) : null}
                  {selectedNode.url ? (
                    <a
                      href={selectedNode.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="link inline-flex items-center gap-1 text-[13px] font-medium"
                    >
                      Original URL <ExternalLink aria-hidden className="size-3" />
                    </a>
                  ) : null}
                </div>
              </div>
            ) : (
              <p className="text-[14px] text-fg-3">Select a node in the graph to inspect its details.</p>
            )}
          </aside>
        </div>
      ) : (
        <div className="space-y-2" data-section="graph-accessible-list">
          <ul className="divide-y divide-line rounded-xl border border-line bg-surface/50" aria-label="Graph nodes">
            {graph.nodes.map((node) => (
              <li key={node.id} data-node-id={node.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
                <div className="min-w-0">
                  <p className="font-medium text-fg">{node.label}</p>
                  <p className="text-[13px] text-fg-2">{node.sublabel}</p>
                  {node.kind === "unreachable" && node.url ? (
                    <p className="break-all text-[12.5px] text-fg-3"><code>{node.url}</code></p>
                  ) : null}
                  {edgesForNode(node.id).map((edge) => (
                    <p key={edge.id} className="text-[13px] text-fg-2">{describeEdge(edge)}</p>
                  ))}
                </div>
                <div className="flex flex-wrap gap-2">
                  {node.versionId ? (
                    <button
                      type="button"
                      className="button-secondary"
                      onClick={() => onOpenArtifact(node.versionId!)}
                    >
                      Read saved copy
                    </button>
                  ) : null}
                  {node.requestId && canContribute ? (
                    <button
                      type="button"
                      className="button-primary"
                      onClick={() => onContributeRequest(node.requestId!)}
                    >
                      Submit primary source
                    </button>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
