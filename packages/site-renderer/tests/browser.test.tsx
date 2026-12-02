// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderSite, Site } from "../src";
import { classicTemplate, fullDraft, maliciousDraft, minimalDraft } from "./fixtures";

describe("<Site /> and renderSite() in browser environment", () => {
  it("renders identical DOM trees in jsdom and Node renderSite()", () => {
    for (const draft of [fullDraft, minimalDraft, maliciousDraft]) {
      const { container } = render(
        <Site draft={draft} template={classicTemplate} mode="preview" />,
      );
      const rendered = renderSite({ draft, template: classicTemplate, mode: "publish" });

      const parsedFromStatic = document.createElement("div");
      parsedFromStatic.innerHTML = rendered.bodyHtml;

      expect(container.innerHTML).toBe(parsedFromStatic.innerHTML);
      expect(
        container.firstElementChild?.isEqualNode(parsedFromStatic.firstElementChild ?? null),
      ).toBe(true);
    }
  });

  it("renders expected accessible portfolio content from fullDraft", () => {
    render(<Site draft={fullDraft} template={classicTemplate} mode="preview" />);

    expect(screen.getByRole("heading", { level: 1, name: "Alex Popescu" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "About" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Experience" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Projects" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Skills" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Education" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Contact" })).toBeInTheDocument();

    const projectLink = screen.getByRole("link", { name: "portfolio-api" });
    expect(projectLink).toHaveAttribute(
      "href",
      "https://github.com/alex-popescu-dev/portfolio-api",
    );
  });

  it("produces zero script elements, zero event attributes, and zero unsafe hrefs in the DOM for maliciousDraft", () => {
    const { container } = render(
      <Site draft={maliciousDraft} template={classicTemplate} mode="preview" />,
    );

    expect(container.querySelectorAll("script, iframe, svg")).toHaveLength(0);
    for (const element of container.querySelectorAll("*")) {
      for (const attr of Array.from(element.attributes)) {
        expect(attr.name.toLowerCase().startsWith("on")).toBe(false);
      }
    }

    const links = Array.from(container.querySelectorAll("a"));
    expect(links.length).toBeGreaterThan(0);
    for (const anchor of links) {
      const href = anchor.getAttribute("href") ?? "";
      expect(href.startsWith("https://") || href.startsWith("mailto:")).toBe(true);
    }
  });
});
