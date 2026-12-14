import { ApiError, NetworkError } from "../../api/index.ts";
import { MAX_UPLOAD_BYTES } from "./limits.ts";
import {
  mapSubmitError,
  normalizeGithubUsername,
  validateSourceForm,
  type SourceFormValues,
} from "./validation.ts";

function file(name: string, size = 10, type = "") {
  const f = new File(["x"], name, { type });
  Object.defineProperty(f, "size", { value: size });
  return f;
}

const valid: SourceFormValues = {
  cv: file("cv.pdf"),
  githubUsername: "",
  linkedinPdf: null,
  linkedinConsent: false,
  templateId: "classic",
};

function apiError(status: number, code: ApiError["code"], extra: Partial<ApiError> = {}) {
  return new ApiError({
    status,
    code,
    message: extra.message ?? "Server says no.",
    requestId: "req-1",
    details: extra.details ?? [],
    retryAfterSeconds: extra.retryAfterSeconds ?? null,
  });
}

describe("normalizeGithubUsername", () => {
  it.each([
    ["octocat", "octocat"],
    ["  octo-cat  ", "octo-cat"],
    ["https://github.com/octocat", "octocat"],
    ["https://github.com/octocat/", "octocat"],
    ["http://www.github.com/Octo-Cat", "Octo-Cat"],
    ["GitHub.com/octocat", "octocat"],
    ["a".repeat(39), "a".repeat(39)],
  ])("turns %j into %j", (input, expected) => {
    expect(normalizeGithubUsername(input)).toBe(expected);
  });

  it("returns an empty string for an empty value", () => {
    expect(normalizeGithubUsername("   ")).toBe("");
  });

  it.each([
    "octo cat",
    "octo_cat",
    "-octocat",
    "octocat-",
    "octo--cat",
    "a".repeat(40),
    "https://github.com/octocat/repo",
    "https://github.com/octocat?tab=repositories",
    "https://gitlab.com/octocat",
    "https://evil.com/github.com/octocat",
    "@octocat",
  ])("rejects %j", (input) => {
    expect(normalizeGithubUsername(input)).toBeNull();
  });
});

describe("validateSourceForm", () => {
  it("accepts a CV and a template", () => {
    expect(validateSourceForm(valid)).toEqual({});
  });

  it("requires a CV and a template", () => {
    expect(validateSourceForm({ ...valid, cv: null, templateId: null })).toEqual({
      cv: "Add your CV.",
      templateId: "Pick a template.",
    });
  });

  it("accepts a DOCX CV, also by MIME type alone", () => {
    expect(validateSourceForm({ ...valid, cv: file("cv.DOCX") })).toEqual({});
    expect(
      validateSourceForm({
        ...valid,
        cv: file(
          "cv",
          10,
          "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
      }),
    ).toEqual({});
  });

  it("rejects other CV types, empty files and files over the limit", () => {
    expect(validateSourceForm({ ...valid, cv: file("cv.doc") }).cv).toBe(
      "Upload a PDF or DOCX file.",
    );
    expect(validateSourceForm({ ...valid, cv: file("cv.pdf", 0) }).cv).toBe("This file is empty.");
    expect(
      validateSourceForm({ ...valid, cv: file("cv.pdf", MAX_UPLOAD_BYTES) }).cv,
    ).toBeUndefined();
    expect(validateSourceForm({ ...valid, cv: file("cv.pdf", MAX_UPLOAD_BYTES + 1) }).cv).toBe(
      "This file is too large. The limit is 10 MB.",
    );
  });

  it("only accepts a PDF for LinkedIn and requires consent for it", () => {
    expect(
      validateSourceForm({ ...valid, linkedinPdf: file("profile.docx"), linkedinConsent: true }),
    ).toEqual({ linkedinPdf: "Upload a PDF file." });
    expect(validateSourceForm({ ...valid, linkedinPdf: file("profile.pdf") })).toEqual({
      linkedinConsent: "Confirm that we may process your LinkedIn PDF, or remove it.",
    });
    expect(
      validateSourceForm({ ...valid, linkedinPdf: file("profile.pdf"), linkedinConsent: true }),
    ).toEqual({});
  });

  it("rejects an invalid GitHub value", () => {
    expect(validateSourceForm({ ...valid, githubUsername: "not a user" }).githubUsername).toBe(
      "Enter a GitHub username or a link like https://github.com/your-name.",
    );
  });
});

describe("mapSubmitError", () => {
  const withLinkedin = { ...valid, linkedinPdf: file("profile.pdf"), linkedinConsent: true };

  it("puts 413 on the CV when it is the only file", () => {
    expect(mapSubmitError(apiError(413, "FILE_TOO_LARGE"), valid)).toEqual({
      fields: { cv: "This file is too large. The limit is 10 MB." },
      form: null,
    });
  });

  it("puts 413 on the file that is over the limit", () => {
    const values = { ...withLinkedin, linkedinPdf: file("profile.pdf", MAX_UPLOAD_BYTES + 1) };
    expect(mapSubmitError(apiError(413, "FILE_TOO_LARGE"), values).fields).toEqual({
      linkedinPdf: "This file is too large. The limit is 10 MB.",
    });
  });

  it("puts 413 on both files when it can't tell which one", () => {
    const message = "One of your files is too large. Each file can be at most 10 MB.";
    expect(mapSubmitError(apiError(413, "FILE_TOO_LARGE"), withLinkedin).fields).toEqual({
      cv: message,
      linkedinPdf: message,
    });
  });

  it("puts 415 on the CV, or on both files", () => {
    expect(mapSubmitError(apiError(415, "UNSUPPORTED_FILE_TYPE"), valid)).toEqual({
      fields: { cv: "We could not read this file as a PDF or DOCX." },
      form: null,
    });
    expect(
      Object.keys(mapSubmitError(apiError(415, "UNSUPPORTED_FILE_TYPE"), withLinkedin).fields),
    ).toEqual(["cv", "linkedinPdf"]);
  });

  it("puts 422 details on their fields", () => {
    const error = apiError(422, "VALIDATION_ERROR", {
      details: [
        { field: "githubUsername", message: "Invalid GitHub profile." },
        { field: "templateId", message: "A template slug is required." },
      ],
    });
    expect(mapSubmitError(error, valid)).toEqual({
      fields: {
        githubUsername: "Invalid GitHub profile.",
        templateId: "A template slug is required.",
      },
      form: null,
    });
  });

  it("shows 422 details for unknown fields, or no details, in the banner", () => {
    const unknown = apiError(422, "VALIDATION_ERROR", {
      message: "Invalid request fields.",
      details: [{ field: "other", message: "Supply this field only once." }],
    });
    expect(mapSubmitError(unknown, valid)).toEqual({
      fields: {},
      form: { message: "Invalid request fields. Supply this field only once.", requestId: "req-1" },
    });
    expect(mapSubmitError(apiError(422, "VALIDATION_ERROR"), valid).form).toEqual({
      message: "Server says no.",
      requestId: "req-1",
    });
  });

  it("shows other errors in the banner with the request id", () => {
    expect(mapSubmitError(apiError(500, "INTERNAL_ERROR"), valid)).toEqual({
      fields: {},
      form: { message: "Server says no.", requestId: "req-1" },
    });
    expect(
      mapSubmitError(apiError(429, "RATE_LIMITED", { retryAfterSeconds: 30 }), valid).form,
    ).toEqual({ message: "Server says no. Try again in 30 seconds.", requestId: "req-1" });
    expect(mapSubmitError(new NetworkError(new TypeError("offline")), valid).form).toEqual({
      message: "Could not reach the server. Check your connection and try again.",
      requestId: null,
    });
  });
});
