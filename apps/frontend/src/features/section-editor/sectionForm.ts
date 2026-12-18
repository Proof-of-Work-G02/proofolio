/**
 * What the section editor can change, per section type (Shared Data Contracts §9.4, section data
 * schemas in contracts/schemas/website/sections). Everything is edited as plain text: the
 * renderer escapes it, and the server validates the whole draft again before storing it.
 *
 * Fields the editor does not show (HERO and CONTACT `links`, SKILLS `groups`) are kept as they
 * are, so saving a section never drops content.
 */

export type FieldKind = "text" | "textarea" | "lines" | "commaList" | "checkbox";

export interface FieldDef {
  key: string;
  label: string;
  kind: FieldKind;
  required?: boolean;
  hint?: string;
  /** Extra check for a filled-in value. Returns a message when it is not acceptable. */
  check?: (value: string) => string | null;
}

export interface SectionDef {
  label: string;
  /** Fields directly on the section's `data`. */
  fields: FieldDef[];
  /** A repeated group of fields under `data.items`. */
  items?: { noun: string; fields: FieldDef[] };
}

const https = (value: string) =>
  /^https:\/\/\S+$/.test(value) ? null : "Use a full link that starts with https://";
const date = (value: string) =>
  /^[0-9]{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12][0-9]|3[01]))?)?$/.test(value)
    ? null
    : "Use YYYY, YYYY-MM or YYYY-MM-DD";
const email = (value: string) =>
  /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value) ? null : "Enter a valid email address";

export const SECTION_DEFS: Record<string, SectionDef> = {
  HERO: {
    label: "Hero",
    fields: [
      { key: "title", label: "Name or title", kind: "text", required: true },
      { key: "subtitle", label: "Headline", kind: "text" },
    ],
  },
  ABOUT: {
    label: "About you",
    fields: [
      { key: "text", label: "About you", kind: "textarea", required: true },
      { key: "location", label: "Location", kind: "text" },
    ],
  },
  SKILLS: {
    label: "Skills",
    fields: [
      {
        key: "items",
        label: "Skills",
        kind: "lines",
        required: true,
        hint: "One skill per line.",
      },
    ],
  },
  PROJECTS: {
    label: "Projects",
    fields: [],
    items: {
      noun: "project",
      fields: [
        { key: "name", label: "Name", kind: "text", required: true },
        { key: "description", label: "Description", kind: "textarea" },
        { key: "url", label: "Link", kind: "text", check: https },
        {
          key: "technologies",
          label: "Technologies",
          kind: "commaList",
          hint: "Separate with commas.",
        },
      ],
    },
  },
  EXPERIENCE: {
    label: "Experience",
    fields: [],
    items: {
      noun: "job",
      fields: [
        { key: "company", label: "Company", kind: "text", required: true },
        { key: "position", label: "Position", kind: "text", required: true },
        { key: "description", label: "Description", kind: "textarea" },
        {
          key: "startDate",
          label: "Start",
          kind: "text",
          required: true,
          hint: "YYYY or YYYY-MM",
          check: date,
        },
        { key: "endDate", label: "End", kind: "text", hint: "Leave empty if current", check: date },
        { key: "isCurrent", label: "I work here now", kind: "checkbox" },
      ],
    },
  },
  EDUCATION: {
    label: "Education",
    fields: [],
    items: {
      noun: "school",
      fields: [
        { key: "institution", label: "School", kind: "text", required: true },
        { key: "degree", label: "Degree", kind: "text" },
        { key: "fieldOfStudy", label: "Field of study", kind: "text" },
        { key: "startDate", label: "Start", kind: "text", hint: "YYYY or YYYY-MM", check: date },
        { key: "endDate", label: "End", kind: "text", hint: "YYYY or YYYY-MM", check: date },
      ],
    },
  },
  CONTACT: {
    label: "Contact",
    fields: [
      { key: "email", label: "Email", kind: "text", check: email },
      { key: "phone", label: "Phone", kind: "text" },
    ],
  },
};

export type Values = Record<string, string>;

export interface FormState {
  fields: Values;
  items: Values[];
}

/** A map from a field path ("title", "items.0.name") to its message. */
export type FormErrors = Record<string, string>;

type Data = Record<string, unknown>;

export function isEditable(type: string): boolean {
  return type in SECTION_DEFS;
}

function toText(kind: FieldKind, value: unknown): string {
  if (kind === "checkbox") return value === true ? "true" : "";
  if (kind === "lines") return Array.isArray(value) ? value.join("\n") : "";
  if (kind === "commaList") return Array.isArray(value) ? value.join(", ") : "";
  return typeof value === "string" ? value : "";
}

function toValues(fields: FieldDef[], source: Data): Values {
  return Object.fromEntries(fields.map((f) => [f.key, toText(f.kind, source[f.key])]));
}

export function emptyItem(def: SectionDef): Values {
  return toValues(def.items?.fields ?? [], {});
}

export function toFormState(type: string, data: Data): FormState {
  const def = SECTION_DEFS[type];
  if (!def) return { fields: {}, items: [] };
  const rawItems = def.items && Array.isArray(data.items) ? (data.items as Data[]) : [];
  return {
    fields: toValues(def.fields, data),
    items: rawItems.map((item) => toValues(def.items?.fields ?? [], item)),
  };
}

function toValue(kind: FieldKind, text: string): unknown {
  if (kind === "checkbox") return text === "true" ? true : undefined;
  if (kind === "lines")
    return text
      .split("\n")
      .map((l) => l.trim())
      .filter(Boolean);
  if (kind === "commaList")
    return text
      .split(",")
      .map((l) => l.trim())
      .filter(Boolean);
  const trimmed = text.trim();
  return trimmed === "" ? undefined : trimmed;
}

function isBlank(value: unknown): boolean {
  return value === undefined || (Array.isArray(value) && value.length === 0);
}

function readFields(fields: FieldDef[], values: Values, prefix: string, errors: FormErrors): Data {
  const out: Data = {};
  for (const field of fields) {
    const text = values[field.key] ?? "";
    const value = toValue(field.kind, text);
    const path = `${prefix}${field.key}`;
    if (isBlank(value)) {
      if (field.required) errors[path] = `${field.label} is required.`;
      continue;
    }
    if (field.check && typeof value === "string") {
      const message = field.check(value);
      if (message) errors[path] = message;
    }
    if (field.kind === "lines" || field.kind === "commaList") {
      const bad = (value as string[]).map((v) => field.check?.(v)).find(Boolean);
      if (bad) errors[path] = bad;
    }
    out[field.key] = value;
  }
  return out;
}

/**
 * The `data` object to send, or the problems to show. `original` supplies the fields the form
 * does not edit.
 */
export function fromFormState(
  type: string,
  state: FormState,
  original: Data,
): { data: Data; errors: null } | { data: null; errors: FormErrors } {
  const def = SECTION_DEFS[type];
  if (!def) return { data: null, errors: { form: "This section can't be edited." } };
  const errors: FormErrors = {};
  const shown = new Set(def.fields.map((f) => f.key));
  if (def.items) shown.add("items");
  // Fields the form doesn't show stay as they are.
  const data: Data = Object.fromEntries(Object.entries(original).filter(([k]) => !shown.has(k)));
  Object.assign(data, readFields(def.fields, state.fields, "", errors));

  if (def.items) {
    const itemFields = def.items.fields;
    const kept = state.items.filter((item) =>
      itemFields.some((f) => !isBlank(toValue(f.kind, item[f.key] ?? ""))),
    );
    if (kept.length === 0) {
      errors.items = `Keep at least one ${def.items.noun}.`;
    }
    data.items = kept.map((item, index) => {
      const read = readFields(itemFields, item, `items.${index}.`, errors);
      // An ended job is not current.
      if (read.endDate !== undefined && read.isCurrent === true) {
        errors[`items.${index}.endDate`] = "A current job has no end date.";
      }
      return read;
    });
  }
  return Object.keys(errors).length > 0 ? { data: null, errors } : { data, errors: null };
}
