import { renderSite, resolveSections, type WebsiteDraft } from "@proofolio/site-renderer";
import { PAYLOAD_LIMIT_BYTES, RENDERER_VERSION } from "./config";
import { errorBody, type ErrorResponse } from "./errors";
import { log } from "./log";
import { validateRenderRequest } from "./schema";
import { loadTemplate } from "./templates";

/** `RenderRequest` (contracts/schemas/http/render-request.schema.json). */
export interface RenderRequest {
  draft: WebsiteDraft;
  templateId: string;
  templateVersion: string;
}

export interface RenderedFile {
  path: string;
  contentType: string;
  contentBase64: string;
}

/** `RenderResponse` (contracts/schemas/http/render-response.schema.json). */
export interface RenderResponse {
  files: RenderedFile[];
  rendererVersion: string;
}

export interface RenderOutcome {
  status: number;
  body: RenderResponse | ErrorResponse;
}

export const STYLESHEET_PATH = "assets/style.css";

function file(path: string, contentType: string, content: string): RenderedFile {
  return { path, contentType, contentBase64: Buffer.from(content, "utf8").toString("base64") };
}

/**
 * The one render function behind both entry points (HTTP and Lambda). Validates the request
 * against the contract, loads the pinned template bundle, renders in `publish` mode and returns
 * the files with `index.html` last, the order the Publisher uploads them in.
 */
export function render(input: unknown, requestId: string): RenderOutcome {
  const details = validateRenderRequest(input);
  if (details.length > 0) {
    log("WARN", "render.rejected", "Render request failed schema validation.", {
      requestId,
      errorCode: "VALIDATION_ERROR",
      fields: details.map((detail) => detail.field),
    });
    return {
      status: 422,
      body: errorBody(
        "VALIDATION_ERROR",
        "The draft does not match the contract.",
        requestId,
        details,
      ),
    };
  }

  const { draft, templateId, templateVersion } = input as RenderRequest;
  const template = loadTemplate(templateId, templateVersion);
  if (!template) {
    log("WARN", "render.rejected", "Unknown template or version.", {
      requestId,
      errorCode: "NOT_FOUND",
      templateId,
      templateVersion,
    });
    return {
      status: 404,
      body: errorBody(
        "NOT_FOUND",
        `Template ${templateId} ${templateVersion} does not exist.`,
        requestId,
      ),
    };
  }

  const context = { requestId, websiteId: draft.websiteId, templateId, templateVersion };
  let files: RenderedFile[];
  try {
    // Sections the template does not list, empty sections and unsafe URLs are skipped by the
    // renderer. Publish mode returns no warnings, so ask the resolver for them and log them.
    for (const warning of resolveSections(draft, template.manifest, "preview").warnings) {
      log("WARN", "render.section_skipped", warning.message, {
        ...context,
        warningCode: warning.code,
        sectionId: warning.sectionId,
        sectionType: warning.sectionType,
      });
    }
    const { html } = renderSite({
      draft,
      template,
      mode: "publish",
      stylesheetHref: STYLESHEET_PATH,
    });
    files = [
      file(STYLESHEET_PATH, "text/css; charset=utf-8", template.css),
      file("index.html", "text/html; charset=utf-8", html),
    ];
  } catch (error) {
    log("ERROR", "render.failed", "Renderer threw while rendering the draft.", {
      ...context,
      errorCode: "PUBLISH_ASSET_ERROR",
      errorType: error instanceof Error ? error.name : typeof error,
    });
    return { status: 500, body: errorBody("PUBLISH_ASSET_ERROR", "Rendering failed.", requestId) };
  }

  const body: RenderResponse = { files, rendererVersion: RENDERER_VERSION };
  const size = Buffer.byteLength(JSON.stringify(body), "utf8");
  if (size > PAYLOAD_LIMIT_BYTES) {
    log("ERROR", "render.failed", "Rendered site is over the 6 MB response limit.", {
      ...context,
      errorCode: "PUBLISH_ASSET_ERROR",
      responseBytes: size,
    });
    return {
      status: 500,
      body: errorBody(
        "PUBLISH_ASSET_ERROR",
        "The rendered site is over the 6 MB limit.",
        requestId,
      ),
    };
  }

  log("INFO", "render.completed", "Rendered the site.", { ...context, responseBytes: size });
  return { status: 200, body };
}
