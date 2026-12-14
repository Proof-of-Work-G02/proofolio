/**
 * Most mock data comes from contracts/examples/. The template list comes from the generated
 * registry so local picker previews stay in step with released templates.
 */
import type {
  CreateJobResponse,
  ErrorResponse,
  JobStatusResponse,
  PublishResponse,
  SectionType,
  TemplateManifest,
  TemplateListResponse,
  WebsiteListResponse,
  WebsitePreview,
} from "@proofolio/contract-types";
import createJobResponse from "../../../../../contracts/examples/create-job-response.json";
import errorResponse from "../../../../../contracts/examples/error-response.json";
import jobStatusResponse from "../../../../../contracts/examples/job-status-response.json";
import publishResponse from "../../../../../contracts/examples/publish-response.json";
import websiteListResponse from "../../../../../contracts/examples/website-list-response.json";
import websitePreview from "../../../../../contracts/examples/website-preview.json";
import templateRegistry from "../../../../../packages/templates/registry.json";

type RegistryManifest = Pick<
  TemplateManifest,
  "id" | "version" | "name" | "description" | "thumbnail"
> & {
  sections: { required: string[]; optional: string[] };
};

const sectionTypes: ReadonlySet<string> = new Set([
  "HERO",
  "ABOUT",
  "EXPERIENCE",
  "EDUCATION",
  "SKILLS",
  "PROJECTS",
  "CONTACT",
]);

function isSectionType(section: string): section is SectionType {
  return sectionTypes.has(section);
}

function toSectionTypes(sections: string[]): SectionType[] {
  return sections.map((section) => {
    if (!isSectionType(section)) {
      throw new Error(`Unknown template section in generated registry: ${section}`);
    }
    return section;
  });
}

// build:templates emits full manifests in id/ascending-version order for Core Backend.
const generatedManifests: RegistryManifest[] = templateRegistry;
const latestManifestById = new Map<string, RegistryManifest>();
for (const manifest of generatedManifests) {
  latestManifestById.set(manifest.id, manifest);
}

const localTemplateListResponse: TemplateListResponse = {
  templates: [...latestManifestById.values()].map((manifest) => ({
    id: manifest.id,
    version: manifest.version,
    name: manifest.name,
    description: manifest.description,
    sections: {
      required: toSectionTypes(manifest.sections.required),
      optional: toSectionTypes(manifest.sections.optional),
    },
    // Vite serves copied bundles locally; production URLs are composed by Core Backend.
    thumbnailUrl: `/templates/${manifest.id}/${manifest.version}/${manifest.thumbnail}`,
  })),
};

export const fixtures = {
  createJobResponse: createJobResponse as CreateJobResponse,
  /** A PUBLISHED job. */
  jobStatusResponse: jobStatusResponse as JobStatusResponse,
  /** status PUBLISHING (the 202 answer). */
  publishResponse: publishResponse as PublishResponse,
  templateListResponse: localTemplateListResponse,
  websiteListResponse: websiteListResponse as WebsiteListResponse,
  websitePreview: websitePreview as WebsitePreview,
  /** 409 SLUG_TAKEN. */
  errorResponse: errorResponse as ErrorResponse,
} as const;

/** CSRF token returned by the mocked GET /auth/me. Not a contract value (see csrf.ts). */
export const MOCK_CSRF_TOKEN = "mock-csrf-token";
