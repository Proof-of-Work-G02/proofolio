import type { ComponentType } from "react";
import type {
  AboutSectionData,
  ContactSectionData,
  EducationSectionData,
  ExperienceSectionData,
  HeroSectionData,
  Link,
  ProjectsSectionData,
  SectionType,
  SkillsSectionData,
  TemplateManifest,
  WebsiteContent,
  WebsiteDraft,
  WebsitePreview,
} from "@proofolio/contract-types";

export type {
  AboutSectionData,
  ContactSectionData,
  EducationSectionData,
  ExperienceSectionData,
  HeroSectionData,
  Link,
  ProjectsSectionData,
  SectionType,
  SkillsSectionData,
  TemplateManifest,
  WebsiteContent,
  WebsiteDraft,
  WebsitePreview,
};

/** Rendering context: live frontend preview or static published site. */
export type RenderMode = "preview" | "publish";

/** Map from contract section type to its validated `data` shape. */
export interface SectionDataByType {
  HERO: HeroSectionData;
  ABOUT: AboutSectionData;
  EXPERIENCE: ExperienceSectionData;
  EDUCATION: EducationSectionData;
  SKILLS: SkillsSectionData;
  PROJECTS: ProjectsSectionData;
  CONTACT: ContactSectionData;
}

/** Props passed to every default or template-overridden section component. */
export interface SectionComponentProps<T extends SectionType = SectionType> {
  id: string;
  data: SectionDataByType[T];
}

/** Registry of section components keyed by `SectionType`. */
export type SectionComponentMap = {
  [K in SectionType]: ComponentType<SectionComponentProps<K>>;
};

/** Template bundle consumed by `<Site />` and `renderSite()`. */
export interface SiteTemplate {
  manifest: TemplateManifest;
  css: string;
  components?: Partial<SectionComponentMap>;
}

/** Untrusted or forward-compatible section entry inside a draft input. */
export interface UnknownDraftSection {
  id: string;
  type: string;
  data: unknown;
}

export type RenderDraftSection = WebsiteContent["sections"][number] | UnknownDraftSection;

/** Draft or preview payload accepted by `<Site />` and `renderSite()`. */
export type RenderDraftInput =
  | WebsiteDraft
  | WebsitePreview
  | {
      schemaVersion?: number;
      websiteId?: string;
      profileId?: string;
      templateId?: string;
      templateVersion?: string;
      status?: string;
      content: {
        sections: readonly RenderDraftSection[];
      };
    };

export type RenderWarningCode =
  | "UNKNOWN_SECTION"
  | "UNSUPPORTED_SECTION"
  | "DROPPED_URL"
  | "ITEMS_TRUNCATED"
  | "MISSING_REQUIRED_SECTION"
  | "EMPTY_SECTION_OMITTED";

export interface RenderWarning {
  code: RenderWarningCode;
  sectionId?: string;
  sectionType?: string;
  message: string;
}

/** Sanitized, ordered section ready to render. */
export type ResolvedSection = {
  [K in SectionType]: {
    id: string;
    type: K;
    data: SectionDataByType[K];
  };
}[SectionType];

export interface RenderSiteOptions {
  draft: RenderDraftInput;
  template: SiteTemplate;
  mode: RenderMode;
  /** Stylesheet href used when CSS is linked externally (defaults to `assets/style.css`). */
  stylesheetHref?: string;
  /** Override whether CSS is inlined in `<style>` (defaults to `true` in preview, `false` in publish). */
  inlineCss?: boolean;
}

export interface RenderSiteResult {
  html: string;
  bodyHtml: string;
  css: string;
  warnings: RenderWarning[];
}

export interface SiteProps {
  draft: RenderDraftInput;
  template: SiteTemplate;
  mode?: RenderMode;
}
