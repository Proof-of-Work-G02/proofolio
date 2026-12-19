import type { ReactElement } from "react";
import { buildSkillsProjectsGraph, type SkillsProjectsGraph } from "./graph";
import type { ResolvedSection } from "./types";

const TOGGLE_ID = "pf-graph-toggle";
const MAX_LABEL = 22;
const CENTER = 320;
const VIEW_X = -170;
const VIEW_WIDTH = 980;

function truncate(label: string): string {
  return label.length > MAX_LABEL ? `${label.slice(0, MAX_LABEL - 1)}…` : label;
}

/**
 * Static graph styles. Everything is CSS: the "Graph view" button is a label for a visually
 * hidden checkbox, and highlighting uses `:has()` + hover/focus. Published sites run under a CSP
 * that forbids scripts and the preview iframe is sandboxed, so no JavaScript may be needed.
 * Colors come from the template's `--pf-*` variables with fallbacks, so every template themes it.
 */
const BASE_CSS = `
.pf-graph-view{--g-bg:var(--pf-bg,#fff);--g-ink:var(--pf-ink,#111827);--g-muted:var(--pf-muted,#4b5563);--g-line:var(--pf-line,#9ca3af);--g-accent:var(--pf-accent,#2563eb);--g-accent2:var(--pf-accent-strong,var(--pf-accent,#7c3aed));--g-surface:var(--pf-surface,var(--pf-bg,#fff))}
.pf-graph-check{position:fixed;right:1.25rem;bottom:1.25rem;width:1px;height:1px;opacity:0;margin:0}
.pf-graph-open{position:fixed;right:1.25rem;bottom:1.25rem;z-index:40;padding:.7rem 1.1rem;border-radius:999px;border:1px solid var(--g-accent);background:var(--g-surface);color:var(--g-ink);font:600 .95rem/1 inherit;font-family:inherit;cursor:pointer;box-shadow:0 6px 24px rgb(0 0 0/.3)}
.pf-graph-open:hover{background:var(--g-accent);color:var(--g-bg)}
.pf-graph-check:focus-visible+.pf-graph-open{outline:3px solid var(--g-accent2);outline-offset:3px}
.pf-graph-panel{display:none;position:fixed;inset:0;z-index:50;background:var(--g-bg);overflow:auto;overscroll-behavior:contain;padding:1rem;color:var(--g-ink)}
.pf-graph-check:checked~.pf-graph-panel{display:flex;flex-direction:column;align-items:center}
.pf-graph-head{display:flex;width:100%;max-width:960px;align-items:center;justify-content:space-between;gap:1rem}
.pf-graph-title{margin:0;font-size:1.25rem}
.pf-graph-close{padding:.5rem .9rem;border-radius:999px;border:1px solid var(--g-line);background:var(--g-surface);color:var(--g-ink);cursor:pointer;font:inherit}
.pf-graph-close:hover{border-color:var(--g-accent)}
.pf-graph-hint{width:100%;max-width:960px;margin:.25rem 0 0;color:var(--g-muted);font-size:.9rem}
.pf-graph-legend{display:flex;gap:1rem;width:100%;max-width:960px;margin:.5rem 0;color:var(--g-muted);font-size:.85rem}
.pf-graph-legend i{display:inline-block;width:.7rem;height:.7rem;border-radius:50%;margin-right:.35rem;vertical-align:middle}
.pf-gl-p{background:var(--g-accent)}
.pf-gl-s{border:2px solid var(--g-accent2)}
.pf-graph-svg{width:100%;max-width:960px;height:auto;flex:1 1 auto;min-height:0}
.pf-gedge{stroke:var(--g-line);stroke-width:1.2;opacity:.55;transition:opacity .15s,stroke .15s}
.pf-gnode{outline:none;cursor:default}
.pf-gnode circle{transition:opacity .15s}
.pf-gnode.pf-gp circle{fill:var(--g-accent)}
.pf-gnode.pf-gs circle{fill:var(--g-surface);stroke:var(--g-accent2);stroke-width:2}
.pf-gnode text{fill:var(--g-ink);font-size:13px;font-family:inherit;paint-order:stroke;stroke:var(--g-bg);stroke-width:4px;transition:opacity .15s}
.pf-gnode.pf-gp text{font-weight:700;font-size:14px;paint-order:stroke;stroke:var(--g-bg);stroke-width:4px}
.pf-graph-svg:has(.pf-gnode:hover,.pf-gnode:focus-visible) .pf-gnode{opacity:.2}
.pf-graph-svg:has(.pf-gnode:hover,.pf-gnode:focus-visible) .pf-gedge{opacity:.08}
.pf-gnode:hover circle,.pf-gnode:focus-visible circle{stroke:var(--g-ink);stroke-width:3}
@media (prefers-reduced-motion:reduce){.pf-gedge,.pf-gnode circle,.pf-gnode text{transition:none}}
@media print{.pf-graph-view{display:none}}
`;

/** Per-node rules that bring a hovered/focused node, its neighbors and its links back to full strength. */
function highlightCss(graph: SkillsProjectsGraph): string {
  return graph.nodes
    .map((node) => {
      const active = `.pf-graph-svg:has(.pf-gn-${node.index}:hover,.pf-gn-${node.index}:focus-visible)`;
      const targets = [`.pf-gn-${node.index}`, ...node.neighbors.map((n) => `.pf-gn-${n}`)];
      return (
        `${targets.map((t) => `${active} ${t}`).join(",")}{opacity:1}` +
        `${active} .pf-ge-${node.index}{opacity:1;stroke:var(--g-accent);stroke-width:2.2}`
      );
    })
    .join("\n");
}

function GraphSvg({ graph }: { graph: SkillsProjectsGraph }): ReactElement {
  return (
    <svg
      className="pf-graph-svg"
      viewBox={`${VIEW_X} 0 ${VIEW_WIDTH} ${graph.height}`}
      role="group"
      aria-label="Skills and projects graph"
    >
      <g aria-hidden="true">
        {graph.edges.map((edge) => {
          const a = graph.nodes[edge.from];
          const b = graph.nodes[edge.to];
          if (!a || !b) return null;
          return (
            <line
              key={`${edge.from}-${edge.to}`}
              className={`pf-gedge pf-ge-${edge.from} pf-ge-${edge.to}`}
              x1={a.x}
              y1={a.y}
              x2={b.x}
              y2={b.y}
            />
          );
        })}
      </g>
      {graph.nodes.map((node) => {
        const isProject = node.kind === "project";
        const dx = node.x - CENTER;
        const dy = node.y - CENTER;
        // Project labels sit under the dot; skill labels go outward, away from the center.
        const anchor = isProject
          ? "middle"
          : Math.abs(dx) < 30
            ? "middle"
            : dx > 0
              ? "start"
              : "end";
        const labelX = isProject ? node.x : node.x + (anchor === "middle" ? 0 : dx > 0 ? 14 : -14);
        const labelY = isProject
          ? node.y + 22
          : node.y + (anchor === "middle" ? (dy > 0 ? 24 : -16) : 4);
        const connected = node.neighbors.length > 0;
        return (
          <g
            key={node.index}
            className={`pf-gnode ${isProject ? "pf-gp" : "pf-gs"} pf-gn-${node.index}`}
            tabIndex={0}
            role="img"
            aria-label={`${isProject ? "Project" : "Skill"}: ${node.label}`}
            opacity={connected || isProject ? undefined : 0.6}
          >
            <title>{node.label}</title>
            <circle cx={node.x} cy={node.y} r={isProject ? 11 : 7} />
            <text x={labelX} y={labelY} textAnchor={anchor}>
              {truncate(node.label)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

/**
 * The "Graph view" button and the overlay it opens: skills and projects as a network where each
 * project links to the technologies it used. Derived entirely from the existing SKILLS and
 * PROJECTS section data, so it needs no new field in the contracts. Renders nothing when the draft
 * has too few links to be worth showing. Pure markup + CSS: identical in preview and publish.
 */
export function GraphView({
  sections,
}: {
  sections: readonly ResolvedSection[];
}): ReactElement | null {
  const graph = buildSkillsProjectsGraph(sections);
  if (!graph) return null;

  return (
    <div className="pf-graph-view" data-graph-nodes={graph.nodes.length}>
      <input id={TOGGLE_ID} className="pf-graph-check" aria-label="Graph view" type="checkbox" />
      <label htmlFor={TOGGLE_ID} className="pf-graph-open" aria-hidden="true">
        Graph view
      </label>
      <section className="pf-graph-panel" aria-label="Skills and projects graph view">
        <div className="pf-graph-head">
          <h2 className="pf-graph-title">Skills &amp; projects</h2>
          <label htmlFor={TOGGLE_ID} className="pf-graph-close">
            Close
          </label>
        </div>
        <p className="pf-graph-hint">Hover or focus a node to see what it connects to.</p>
        <p className="pf-graph-legend">
          <span>
            <i className="pf-gl-p" />
            Project
          </span>
          <span>
            <i className="pf-gl-s" />
            Skill
          </span>
        </p>
        <style>{BASE_CSS + highlightCss(graph)}</style>
        <GraphSvg graph={graph} />
      </section>
    </div>
  );
}
