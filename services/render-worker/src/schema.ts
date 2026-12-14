import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import Ajv2020, { type ErrorObject, type ValidateFunction } from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { contractSchemasDir } from "./config";
import type { ErrorDetail } from "./errors";

const SCHEMA_BASE = "https://proofolio.dev/contracts/schemas";
const RENDER_REQUEST_ID = `${SCHEMA_BASE}/http/render-request.schema.json`;
const WEBSITE_DRAFT_ID = `${SCHEMA_BASE}/website/website-draft.schema.json`;
const MAX_DETAILS = 50;

interface Validators {
  request: ValidateFunction;
  /** One validator per `oneOf` branch of the draft's `section`, keyed by section type. */
  sectionByType: Map<string, ValidateFunction>;
}

let cached: Validators | undefined;

function walkSchemas(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) return walkSchemas(path);
    return entry.name.endsWith(".schema.json") ? [path] : [];
  });
}

function loadValidators(): Validators {
  if (cached) return cached;
  const ajv = new Ajv2020({ strict: true, strictRequired: false, allErrors: true });
  addFormats(ajv);
  let draftSchema:
    { $defs: { section: { oneOf: { properties: { type: { const: string } } }[] } } } | undefined;
  for (const path of walkSchemas(contractSchemasDir())) {
    const schema = JSON.parse(readFileSync(path, "utf8")) as { $id?: string };
    ajv.addSchema(schema);
    if (schema.$id === WEBSITE_DRAFT_ID) draftSchema = schema as typeof draftSchema;
  }
  const request = ajv.getSchema(RENDER_REQUEST_ID);
  if (!request || !draftSchema) {
    throw new Error(`Contract schemas not found in ${contractSchemasDir()}`);
  }
  const sectionByType = new Map<string, ValidateFunction>();
  draftSchema.$defs.section.oneOf.forEach((branch, index) => {
    sectionByType.set(
      branch.properties.type.const,
      ajv.compile({ $ref: `${WEBSITE_DRAFT_ID}#/$defs/section/oneOf/${index}` }),
    );
  });
  cached = { request, sectionByType };
  return cached;
}

/** `/draft/content/sections/0/data/title` -> `draft.content.sections[0].data.title`. */
function toField(instancePath: string, extra?: string): string {
  const parts = instancePath.split("/").slice(1);
  if (extra) parts.push(extra);
  let field = "";
  for (const part of parts) {
    const key = part.replace(/~1/g, "/").replace(/~0/g, "~");
    field += /^\d+$/.test(key) ? `[${key}]` : field ? `.${key}` : key;
  }
  return field || "body";
}

function toDetail(error: ErrorObject, prefix = ""): ErrorDetail {
  const extra =
    error.keyword === "required"
      ? String(error.params.missingProperty)
      : error.keyword === "additionalProperties"
        ? String(error.params.additionalProperty)
        : undefined;
  return {
    field: toField(prefix + error.instancePath, extra),
    message: error.message ?? "is invalid",
  };
}

const SECTION_PATH = /^\/draft\/content\/sections\/(\d+)(?:\/|$)/;

/**
 * Validates a `RenderRequest` against the contract schemas. Returns `[]` when valid, otherwise
 * field-level details. A section's errors come from the schema branch for its own type, so the
 * `oneOf` noise from every other section type is not reported.
 */
export function validateRenderRequest(body: unknown): ErrorDetail[] {
  const { request, sectionByType } = loadValidators();
  if (request(body)) return [];

  const details: ErrorDetail[] = [];
  const badSections = new Set<number>();
  for (const error of request.errors ?? []) {
    const match = SECTION_PATH.exec(error.instancePath);
    if (match) badSections.add(Number(match[1]));
    else if (error.keyword !== "oneOf") details.push(toDetail(error));
  }

  const sections = (body as { draft?: { content?: { sections?: unknown[] } } } | null)?.draft
    ?.content?.sections;
  for (const index of [...badSections].sort((a, b) => a - b)) {
    const prefix = `/draft/content/sections/${index}`;
    const section = sections?.[index] as { type?: unknown } | undefined;
    const validate =
      typeof section?.type === "string" ? sectionByType.get(section.type) : undefined;
    if (!validate) {
      details.push({ field: toField(`${prefix}/type`), message: "must be a known section type" });
      continue;
    }
    validate(section);
    for (const error of validate.errors ?? []) details.push(toDetail(error, prefix));
  }

  const unique = new Map(details.map((detail) => [`${detail.field}\n${detail.message}`, detail]));
  const result = [...unique.values()].slice(0, MAX_DETAILS);
  return result.length > 0 ? result : [{ field: "body", message: "does not match RenderRequest" }];
}
