/**
 * Most mock data comes from contracts/examples/. The template list comes from the generated
 * registry so local picker previews stay in step with released templates.
 */
import type {
  CreateJobResponse,
  ErrorResponse,
  JobStatusResponse,
  PublishResponse,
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

// build:templates validates the generated registry before it is imported here.
const generatedTemplateList = templateRegistry as TemplateListResponse;
const localTemplateListResponse: TemplateListResponse = {
  templates: generatedTemplateList.templates.map((template) => ({
    ...template,
    // Vite serves the copied bundle locally; production URLs remain in registry.json.
    thumbnailUrl: `/templates/${template.id}/${template.version}/thumbnail.webp`,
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
