import { describe, expect, it } from "vitest";

function need<T>(value: T | undefined): T {
  if (value === undefined) throw new Error("expected a value");
  return value;
}

import { buildSkillsProjectsGraph, normalizeSkillKey, renderSite, resolveSections } from "../src";
import { classicTemplate, fullDraft, minimalDraft } from "./fixtures";

function resolved(draft: Parameters<typeof resolveSections>[0]) {
  return resolveSections(draft, classicTemplate.manifest, "publish").sections;
}

describe("normalizeSkillKey", () => {
  it("treats spelling variants as the same skill", () => {
    expect(normalizeSkillKey("Node.js")).toBe(normalizeSkillKey("node js"));
    expect(normalizeSkillKey("C++")).not.toBe(normalizeSkillKey("C#"));
  });
});

describe("buildSkillsProjectsGraph", () => {
  const draft = {
    content: {
      sections: [
        { id: "skills", type: "SKILLS", data: { items: ["Python", "React", "Rust"] } },
        {
          id: "projects",
          type: "PROJECTS",
          data: {
            items: [
              { name: "Alpha", technologies: ["python", "Node.js"] },
              { name: "Beta", technologies: ["React", "Python"] },
            ],
          },
        },
      ],
    },
  };

  it("links projects to skills, case-insensitively, and adds undeclared technologies", () => {
    const graph = need(buildSkillsProjectsGraph(resolved(draft)));
    const labels = graph.nodes.map((n) => n.label);
    expect(labels).toEqual(
      expect.arrayContaining(["Alpha", "Beta", "Python", "React", "Rust", "Node.js"]),
    );
    expect(graph.edges).toHaveLength(4);
    const python = need(graph.nodes.find((n) => n.label === "Python"));
    expect(python.neighbors).toHaveLength(2);
  });

  it("is deterministic", () => {
    expect(buildSkillsProjectsGraph(resolved(draft))).toEqual(
      buildSkillsProjectsGraph(resolved(draft)),
    );
  });

  it("returns nothing without enough links", () => {
    expect(buildSkillsProjectsGraph(resolved(minimalDraft))).toBeUndefined();
    const oneEdge = {
      content: {
        sections: [
          {
            id: "projects",
            type: "PROJECTS",
            data: { items: [{ name: "A", technologies: ["Go"] }] },
          },
        ],
      },
    };
    expect(buildSkillsProjectsGraph(resolved(oneEdge))).toBeUndefined();
  });

  it("caps projects and skills", () => {
    const items = Array.from({ length: 30 }, (_, i) => ({
      name: `P${i}`,
      technologies: [`t${i}`, `u${i}`, `v${i}`],
    }));
    const graph = need(
      buildSkillsProjectsGraph(
        resolveSections(
          { content: { sections: [{ id: "projects", type: "PROJECTS", data: { items } }] } },
          { ...classicTemplate.manifest, limits: {} },
          "publish",
        ).sections,
      ),
    );
    expect(graph.nodes.filter((n) => n.kind === "project")).toHaveLength(12);
    expect(graph.nodes.filter((n) => n.kind === "skill").length).toBeLessThanOrEqual(40);
    for (const node of graph.nodes) {
      expect(Number.isFinite(node.x) && Number.isFinite(node.y)).toBe(true);
    }
  });
});

describe("Graph view in rendered sites", () => {
  it("renders the button and an inline SVG with no scripts, identical in preview and publish", () => {
    const publish = renderSite({ draft: fullDraft, template: classicTemplate, mode: "publish" });
    const preview = renderSite({ draft: fullDraft, template: classicTemplate, mode: "preview" });
    expect(publish.bodyHtml).toContain("Graph view");
    expect(publish.bodyHtml).toContain("<svg");
    expect(publish.html).not.toMatch(/<script/i);
    expect(publish.bodyHtml).toBe(preview.bodyHtml);
  });

  it("omits the button when there is nothing to connect", () => {
    const result = renderSite({ draft: minimalDraft, template: classicTemplate, mode: "publish" });
    expect(result.bodyHtml).not.toContain("pf-graph-view");
  });

  it("escapes hostile skill and project names", () => {
    const draft = {
      content: {
        sections: [
          {
            id: "projects",
            type: "PROJECTS",
            data: {
              items: [
                {
                  name: "</style><img src=x onerror=alert(1)>",
                  technologies: ['"><script>x</script>', "Go"],
                },
              ],
            },
          },
        ],
      },
    };
    const { bodyHtml } = renderSite({ draft, template: classicTemplate, mode: "publish" });
    expect(bodyHtml).not.toMatch(/<script/i);
    expect(bodyHtml).not.toContain("<img");
    expect(bodyHtml.match(/<\/style>/g)).toHaveLength(1);
  });
});
