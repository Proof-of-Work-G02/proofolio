/**
 * Mock data taken from the contract examples in contracts/examples/. The contracts CI
 * validates those files against the JSON Schemas, so the mocks cannot drift from the contract
 * without that check failing. JSON imports lose literal types, hence the casts.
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
import templateListResponse from "../../../../../contracts/examples/template-list-response.json";
import websiteListResponse from "../../../../../contracts/examples/website-list-response.json";
import websitePreview from "../../../../../contracts/examples/website-preview.json";

export const fixtures = {
  createJobResponse: createJobResponse as CreateJobResponse,
  /** A PUBLISHED job. */
  jobStatusResponse: jobStatusResponse as JobStatusResponse,
  /** status PUBLISHING (the 202 answer). */
  publishResponse: publishResponse as PublishResponse,
  templateListResponse: templateListResponse as TemplateListResponse,
  websiteListResponse: websiteListResponse as WebsiteListResponse,
  websitePreview: websitePreview as WebsitePreview,
  /** 409 SLUG_TAKEN. */
  errorResponse: errorResponse as ErrorResponse,
} as const;

/** CSRF token returned by the mocked GET /auth/me. Not a contract value (see csrf.ts). */
export const MOCK_CSRF_TOKEN = "mock-csrf-token";
