import type { ResolvedSection } from "./types";

/** Hard caps so a draft can never produce an unreadable graph or a huge page. */
export const GRAPH_MAX_PROJECTS = 12;
export const GRAPH_MAX_SKILLS = 40;
/** Fewer links than this is not a graph worth opening. */
export const GRAPH_MIN_EDGES = 2;

export interface GraphNode {
  /** Stable index used for CSS class names (`pf-gn-<index>`). */
  index: number;
  kind: "project" | "skill";
  label: string;
  x: number;
  y: number;
  /** Indexes of directly connected nodes. */
  neighbors: number[];
}

export interface GraphEdge {
  from: number;
  to: number;
}

export interface SkillsProjectsGraph {
  width: number;
  height: number;
  nodes: GraphNode[];
  edges: GraphEdge[];
}

/** "Node.js", "node js" and "NODEJS" are the same skill. */
export function normalizeSkillKey(name: string): string {
  return name.toLowerCase().replace(/[^\p{L}\p{N}+#]+/gu, "");
}

const SIZE = 640;
const CENTER = SIZE / 2;
const PROJECT_RADIUS = 110;
const SKILL_RADIUS = 255;

function round(value: number): number {
  return Math.round(value * 10) / 10;
}

function polar(radius: number, angle: number): { x: number; y: number } {
  return {
    x: round(CENTER + radius * Math.cos(angle)),
    y: round(CENTER + radius * Math.sin(angle)),
  };
}

/**
 * Builds the skills-and-projects graph from the resolved (already sanitized) sections: every
 * project is linked to the skills it lists under `technologies`. Technologies that are missing
 * from the SKILLS section still become skill nodes, so nothing the draft says is lost.
 *
 * The layout is a pure function of the draft (no randomness, no simulation): projects sit on an
 * inner ring, skills on an outer ring, ordered by the average angle of the projects they connect
 * to so links stay short and rarely cross. The same draft always produces the same SVG, which
 * keeps preview and publish byte-identical. Returns `undefined` when there is nothing to show.
 */
export function buildSkillsProjectsGraph(
  sections: readonly ResolvedSection[],
): SkillsProjectsGraph | undefined {
  const projectItems = sections.flatMap((section) =>
    section.type === "PROJECTS" ? section.data.items : [],
  );
  const declaredSkills = sections.flatMap((section) => {
    if (section.type !== "SKILLS") return [];
    return [...section.data.items, ...(section.data.groups ?? []).flatMap((group) => group.items)];
  });

  const projects = projectItems.slice(0, GRAPH_MAX_PROJECTS);
  if (projects.length === 0) return undefined;

  // Skill label by normalized key; declared skills first so their spelling wins.
  const skillLabels = new Map<string, string>();
  const addSkill = (name: string): string | undefined => {
    const key = normalizeSkillKey(name);
    if (key.length === 0) return undefined;
    if (!skillLabels.has(key)) skillLabels.set(key, name.trim());
    return key;
  };
  for (const skill of declaredSkills) addSkill(skill);
  const links: Array<{ project: number; skill: string }> = [];
  projects.forEach((project, projectIndex) => {
    const seen = new Set<string>();
    for (const tech of project.technologies ?? []) {
      const key = addSkill(tech);
      if (key && !seen.has(key)) {
        seen.add(key);
        links.push({ project: projectIndex, skill: key });
      }
    }
  });
  if (links.length < GRAPH_MIN_EDGES) return undefined;

  // Keep the most connected skills when over the cap; unconnected declared skills go last.
  const degree = new Map<string, number>();
  for (const link of links) degree.set(link.skill, (degree.get(link.skill) ?? 0) + 1);
  const skillKeys = [...skillLabels.keys()]
    .map((key, order) => ({ key, order, degree: degree.get(key) ?? 0 }))
    .sort((a, b) => b.degree - a.degree || a.order - b.order)
    .slice(0, GRAPH_MAX_SKILLS)
    .map((entry) => entry.key);
  const skillKeySet = new Set(skillKeys);

  // Projects on the inner ring, evenly spaced, starting at the top.
  const projectAngle = (index: number) => -Math.PI / 2 + (2 * Math.PI * index) / projects.length;

  // Order skills by the circular mean angle of their projects; unconnected ones are spread last.
  const meanAngle = (key: string): number | undefined => {
    const angles = links.filter((l) => l.skill === key).map((l) => projectAngle(l.project));
    if (angles.length === 0) return undefined;
    const sin = angles.reduce((sum, a) => sum + Math.sin(a), 0);
    const cos = angles.reduce((sum, a) => sum + Math.cos(a), 0);
    return Math.atan2(sin, cos);
  };
  const connected = skillKeys
    .map((key, order) => ({ key, order, angle: meanAngle(key) }))
    .filter(
      (entry): entry is { key: string; order: number; angle: number } => entry.angle !== undefined,
    )
    .sort((a, b) => a.angle - b.angle || a.order - b.order);
  const loose = skillKeys.filter((key) => meanAngle(key) === undefined);
  const orderedSkills = [...connected.map((entry) => entry.key), ...loose];

  const nodes: GraphNode[] = projects.map((project, index) => ({
    index,
    kind: "project",
    label: project.name,
    ...polar(PROJECT_RADIUS, projectAngle(index)),
    neighbors: [],
  }));
  const skillIndex = new Map<string, number>();
  orderedSkills.forEach((key, position) => {
    const index = nodes.length;
    skillIndex.set(key, index);
    nodes.push({
      index,
      kind: "skill",
      label: skillLabels.get(key) ?? key,
      ...polar(SKILL_RADIUS, -Math.PI / 2 + (2 * Math.PI * position) / orderedSkills.length),
      neighbors: [],
    });
  });

  const edges: GraphEdge[] = [];
  for (const link of links) {
    if (!skillKeySet.has(link.skill)) continue;
    const to = skillIndex.get(link.skill);
    if (to === undefined) continue;
    edges.push({ from: link.project, to });
    nodes[link.project]?.neighbors.push(to);
    nodes[to]?.neighbors.push(link.project);
  }
  if (edges.length < GRAPH_MIN_EDGES) return undefined;

  return { width: SIZE, height: SIZE, nodes, edges };
}
