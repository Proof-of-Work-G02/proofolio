import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { api, type ApiClient } from "../../api/index.ts";
import { Button } from "../../components/Button.tsx";
import { ErrorBanner } from "../../components/ErrorBanner.tsx";
import { FileDropzone } from "../../components/FileDropzone.tsx";
import { TextInput } from "../../components/TextInput.tsx";
import { TemplatePicker } from "../template-picker/TemplatePicker.tsx";
import { acceptAttribute, CV_RULE, LINKEDIN_RULE, MAX_UPLOAD_LABEL } from "./limits.ts";
import {
  mapSubmitError,
  normalizeGithubUsername,
  validateSourceForm,
  type FieldErrors,
  type FormError,
  type FormField,
  type SourceFormValues,
} from "./validation.ts";
import "./SourceForm.css";

/** The form has two steps: the sources, then the design (template) step. */
export type SourceFormStep = "sources" | "design";

export interface SourceFormProps {
  /** Called with the new job's id after POST /api/jobs answers 202. */
  onSubmitted: (jobId: string) => void;
  /** Called when the form moves between its two steps, so the page can follow along. */
  onStepChange?: (step: SourceFormStep) => void;
  /** Only for tests and stories. Defaults to the app's Core Backend client. */
  client?: Pick<ApiClient, "createJob" | "listTemplates">;
}

const EMPTY_VALUES: SourceFormValues = {
  cv: null,
  githubUsername: "",
  linkedinPdf: null,
  linkedinConsent: false,
  templateId: null,
};

/** Fields shown on the sources step; an error on any of them sends the user back there. */
const SOURCE_STEP_FIELDS: readonly FormField[] = [
  "cv",
  "githubUsername",
  "linkedinPdf",
  "linkedinConsent",
];

const onSourcesStep = (errors: FieldErrors) =>
  SOURCE_STEP_FIELDS.some((field) => errors[field] !== undefined);

/**
 * The source submission form (FE-26): CV, optional GitHub and LinkedIn PDF, and a template.
 * It runs in two steps: the sources first, then the template showcase. Both are one form and one
 * POST /api/jobs; the steps only split what is on screen.
 * Sends POST /api/jobs (HTTP API Contracts §3.1) and reports the new job id.
 *
 * Checks the fields before sending; the server checks them again, and its 413, 415 and 422
 * answers are shown on the fields they concern (see mapSubmitError). The request is never
 * retried automatically (Communication Standards §6.5), and the submit button is disabled while
 * it is in flight.
 */
export function SourceForm({ onSubmitted, onStepChange, client = api }: SourceFormProps) {
  const consentId = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const inFlight = useRef<AbortController | null>(null);
  const [values, setValues] = useState<SourceFormValues>(EMPTY_VALUES);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<FormError | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [step, setStepState] = useState<SourceFormStep>("sources");
  /** Bumped after a failed submit, so focus moves to the first problem once it renders. */
  const [focusRequest, setFocusRequest] = useState(0);

  useEffect(() => () => inFlight.current?.abort(), []);

  function setStep(next: SourceFormStep) {
    setStepState(next);
    onStepChange?.(next);
    window.scrollTo?.({ top: 0 });
  }

  const pickTemplate = useCallback((templateId: string) => {
    setValues((current) => ({ ...current, templateId }));
    setErrors((current) => {
      if (current.templateId === undefined) return current;
      const rest = { ...current };
      delete rest.templateId;
      return rest;
    });
  }, []);

  useEffect(() => {
    if (focusRequest === 0) return;
    const form = formRef.current;
    const target =
      form?.querySelector<HTMLElement>(
        'input[aria-invalid="true"], fieldset[aria-invalid="true"] input',
      ) ?? form?.querySelector<HTMLElement>(".source-form__banner");
    target?.focus();
  }, [focusRequest]);

  function update<K extends keyof SourceFormValues>(
    field: K,
    value: SourceFormValues[K],
    alsoClear: FormField[] = [],
  ) {
    setValues((current) => ({ ...current, [field]: value }));
    const cleared = new Set<FormField>([field, ...alsoClear]);
    setErrors(
      (current) =>
        Object.fromEntries(
          Object.entries(current).filter(([key]) => !cleared.has(key as FormField)),
        ) as FieldErrors,
    );
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current) return;
    setFormError(null);

    const found = validateSourceForm(values);
    if (step === "sources") {
      // Only the sources are checked here; the template is picked on the next step.
      const sourceErrors = { ...found };
      delete sourceErrors.templateId;
      setErrors(sourceErrors);
      if (onSourcesStep(sourceErrors)) {
        setFocusRequest((count) => count + 1);
      } else {
        setStep("design");
      }
      return;
    }

    const { cv, templateId } = values;
    const githubUsername = normalizeGithubUsername(values.githubUsername);
    if (
      Object.keys(found).length > 0 ||
      cv === null ||
      templateId === null ||
      githubUsername === null
    ) {
      setErrors(found);
      if (onSourcesStep(found)) setStep("sources");
      setFocusRequest((count) => count + 1);
      return;
    }

    const controller = new AbortController();
    inFlight.current = controller;
    setErrors({});
    setSubmitting(true);
    try {
      const response = await client.createJob(
        {
          cv,
          templateId,
          ...(githubUsername ? { githubUsername } : {}),
          ...(values.linkedinPdf ? { linkedinPdf: values.linkedinPdf } : {}),
        },
        { signal: controller.signal },
      );
      onSubmitted(response.jobId);
    } catch (error) {
      if (controller.signal.aborted) return;
      const mapped = mapSubmitError(error, values);
      setErrors(mapped.fields);
      setFormError(mapped.form);
      if (onSourcesStep(mapped.fields)) setStep("sources");
      setFocusRequest((count) => count + 1);
    } finally {
      if (inFlight.current === controller) inFlight.current = null;
      if (!controller.signal.aborted) setSubmitting(false);
    }
  }

  const consentError = errors.linkedinConsent;

  return (
    <form
      ref={formRef}
      className={`source-form source-form--${step}`}
      noValidate
      onSubmit={handleSubmit}
    >
      {formError && (
        <div className="source-form__banner" tabIndex={-1}>
          <ErrorBanner
            message={formError.message}
            {...(formError.requestId ? { requestId: formError.requestId } : {})}
          />
        </div>
      )}

      {step === "sources" ? (
        <>
          <FileDropzone
            label="Your CV"
            hint={`${CV_RULE.label}, up to ${MAX_UPLOAD_LABEL}. Required.`}
            accept={acceptAttribute(CV_RULE)}
            file={values.cv}
            disabled={submitting}
            onFileSelect={(file) => update("cv", file)}
            {...(errors.cv ? { error: errors.cv } : {})}
          />

          <TextInput
            label="GitHub (optional)"
            name="githubUsername"
            hint="Your username or profile link, for example https://github.com/octocat."
            autoComplete="off"
            spellCheck={false}
            value={values.githubUsername}
            disabled={submitting}
            onChange={(event) => update("githubUsername", event.currentTarget.value)}
            {...(errors.githubUsername ? { error: errors.githubUsername } : {})}
          />

          <div className="source-form__linkedin">
            <FileDropzone
              label="LinkedIn profile PDF (optional)"
              hint={`The ${LINKEDIN_RULE.label} you export from your LinkedIn profile, up to ${MAX_UPLOAD_LABEL}.`}
              accept={acceptAttribute(LINKEDIN_RULE)}
              file={values.linkedinPdf}
              disabled={submitting}
              onFileSelect={(file) => {
                update("linkedinPdf", file, ["linkedinConsent"]);
                if (file === null) setValues((current) => ({ ...current, linkedinConsent: false }));
              }}
              {...(errors.linkedinPdf ? { error: errors.linkedinPdf } : {})}
            />
            {values.linkedinPdf && (
              <div className="source-form__consent">
                <input
                  id={consentId}
                  type="checkbox"
                  checked={values.linkedinConsent}
                  disabled={submitting}
                  aria-invalid={consentError ? true : undefined}
                  aria-describedby={consentError ? `${consentId}-error` : undefined}
                  onChange={(event) => update("linkedinConsent", event.currentTarget.checked)}
                />
                <label htmlFor={consentId}>
                  I agree that Proofolio processes this LinkedIn PDF to build my site.
                </label>
                {consentError && (
                  <p
                    className="form-field__error source-form__consent-error"
                    id={`${consentId}-error`}
                  >
                    {consentError}
                  </p>
                )}
              </div>
            )}
          </div>

          <div className="source-form__actions">
            <Button type="submit">Next: choose a design</Button>
          </div>
        </>
      ) : (
        <>
          <TemplatePicker
            value={values.templateId}
            onChange={pickTemplate}
            label="Choose a design"
            selectFirst
            client={client}
            {...(errors.templateId ? { error: errors.templateId } : {})}
            actions={
              <>
                <Button
                  variant="secondary"
                  disabled={submitting}
                  onClick={() => setStep("sources")}
                >
                  Back to your sources
                </Button>
                <Button type="submit" loading={submitting}>
                  Build my site
                </Button>
              </>
            }
          />
        </>
      )}
    </form>
  );
}
