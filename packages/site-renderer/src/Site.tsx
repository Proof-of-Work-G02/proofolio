import type { ReactElement } from "react";
import {
  AboutSection,
  ContactSection,
  EducationSection,
  ExperienceSection,
  HeroSection,
  ProjectsSection,
  SkillsSection,
} from "./sections";
import { GraphView } from "./GraphView";
import type { ResolvedSection, SiteProps, SiteTemplate } from "./types";
import { resolveSections } from "./validate";

function renderSectionNode(section: ResolvedSection, template: SiteTemplate): ReactElement {
  switch (section.type) {
    case "HERO": {
      const Component = template.components?.HERO ?? HeroSection;
      return <Component key={section.id} id={section.id} data={section.data} />;
    }
    case "ABOUT": {
      const Component = template.components?.ABOUT ?? AboutSection;
      return <Component key={section.id} id={section.id} data={section.data} />;
    }
    case "EXPERIENCE": {
      const Component = template.components?.EXPERIENCE ?? ExperienceSection;
      return <Component key={section.id} id={section.id} data={section.data} />;
    }
    case "EDUCATION": {
      const Component = template.components?.EDUCATION ?? EducationSection;
      return <Component key={section.id} id={section.id} data={section.data} />;
    }
    case "SKILLS": {
      const Component = template.components?.SKILLS ?? SkillsSection;
      return <Component key={section.id} id={section.id} data={section.data} />;
    }
    case "PROJECTS": {
      const Component = template.components?.PROJECTS ?? ProjectsSection;
      return <Component key={section.id} id={section.id} data={section.data} />;
    }
    case "CONTACT": {
      const Component = template.components?.CONTACT ?? ContactSection;
      return <Component key={section.id} id={section.id} data={section.data} />;
    }
  }
}

export interface SiteViewProps {
  sections: ResolvedSection[];
  template: SiteTemplate;
}

/** Shared presentational component rendered by both `<Site />` and `renderSite()`. */
export function SiteView({ sections, template }: SiteViewProps): ReactElement {
  const firstSection = sections[0];
  const hasLeadingHero = firstSection?.type === "HERO";
  const mainSections = hasLeadingHero ? sections.slice(1) : sections;

  return (
    <div
      className="pf-site"
      data-template-id={template.manifest.id}
      data-template-version={template.manifest.version}
    >
      {hasLeadingHero && firstSection ? renderSectionNode(firstSection, template) : null}
      {mainSections.length > 0 ? (
        <main className="pf-main">
          {mainSections.map((section) => renderSectionNode(section, template))}
        </main>
      ) : null}
      <GraphView sections={sections} />
    </div>
  );
}

/** Renders a `WebsiteDraft` against a template manifest and optional section component overrides. */
export function Site({ draft, template, mode = "preview" }: SiteProps): ReactElement {
  const { sections } = resolveSections(draft, template.manifest, mode);
  return <SiteView sections={sections} template={template} />;
}
