import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { errorResponse, scenarioHandlers } from "../../api/mocks/handlers.ts";
import { fixtures } from "../../api/mocks/fixtures.ts";
import { config } from "../../config.ts";
import { server, setupMockServer } from "../../test/mockServer.ts";
import { SourceForm } from "./SourceForm.tsx";

setupMockServer();

const jobsUrl = `${config.apiBaseUrl}/jobs`;

const pdf = (name = "cv.pdf") =>
  new File([`%PDF-1.7 ${name.replace(".pdf", "")}`], name, { type: "application/pdf" });

function renderForm() {
  const onSubmitted = vi.fn();
  const user = userEvent.setup({ applyAccept: false });
  render(<SourceForm onSubmitted={onSubmitted} />);
  return { user, onSubmitted };
}

async function fillRequired(user: ReturnType<typeof userEvent.setup>) {
  await user.upload(screen.getByLabelText("Your CV"), pdf());
}

const next = () => screen.getByRole("button", { name: "Next: choose a design" });

/** Goes to the design step; the first template is picked as soon as the list loads. */
async function toDesign(user: ReturnType<typeof userEvent.setup>) {
  await user.click(next());
  await waitFor(() => expect(screen.getByRole("radio", { name: "Classic" })).toBeChecked());
}

/** Records the multipart body of every POST /api/jobs, then answers like the default handler. */
function captureJobs() {
  const bodies: FormData[] = [];
  server.use(
    http.post(jobsUrl, async ({ request }) => {
      bodies.push(await request.formData());
      return HttpResponse.json(fixtures.createJobResponse, { status: 202 });
    }),
  );
  return bodies;
}

const submit = () => screen.getByRole("button", { name: /^Build my site/ });

describe("SourceForm", () => {
  it("sends the CV, normalized GitHub username, LinkedIn PDF and template, then reports the job", async () => {
    const bodies = captureJobs();
    const { user, onSubmitted } = renderForm();

    await fillRequired(user);
    await user.type(screen.getByLabelText("GitHub (optional)"), "https://github.com/octocat/");
    await user.upload(screen.getByLabelText("LinkedIn profile PDF (optional)"), pdf("in.pdf"));
    await user.click(screen.getByRole("checkbox", { name: /processes this LinkedIn PDF/ }));
    await toDesign(user);
    await user.click(submit());

    await waitFor(() => expect(onSubmitted).toHaveBeenCalledWith("job-456"));
    const [body] = bodies;
    expect(bodies).toHaveLength(1);
    // jsdom's File loses its name in Node's FormData; a browser keeps it. Check the content.
    expect(await (body?.get("cv") as Blob).text()).toBe("%PDF-1.7 cv");
    expect(body?.get("templateId")).toBe("classic");
    expect(body?.get("githubUsername")).toBe("octocat");
    expect(await (body?.get("linkedinPdf") as Blob).text()).toBe("%PDF-1.7 in");
  });

  it("leaves out the optional fields when they are empty", async () => {
    const bodies = captureJobs();
    const { user, onSubmitted } = renderForm();

    await fillRequired(user);
    await toDesign(user);
    await user.click(submit());

    await waitFor(() => expect(onSubmitted).toHaveBeenCalled());
    expect([...(bodies[0]?.keys() ?? [])].sort()).toEqual(["cv", "templateId"]);
  });

  it("shows field errors without sending, and focuses the first one", async () => {
    const bodies = captureJobs();
    const { user, onSubmitted } = renderForm();

    await user.type(screen.getByLabelText("GitHub (optional)"), "not a user");
    await user.click(next());

    const cv = screen.getByLabelText("Your CV");
    expect(cv).toHaveAccessibleDescription(expect.stringContaining("Add your CV."));
    expect(cv).toHaveFocus();
    expect(screen.getByLabelText("GitHub (optional)")).toHaveAccessibleDescription(
      expect.stringContaining("Enter a GitHub username"),
    );
    // Still on the sources step: the design step opens only once the sources are fine.
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(bodies).toHaveLength(0);
    expect(onSubmitted).not.toHaveBeenCalled();
  });

  it("rejects a CV that is not a PDF or DOCX", async () => {
    const { user } = renderForm();
    await user.upload(screen.getByLabelText("Your CV"), new File(["x"], "cv.txt"));
    await user.click(next());
    expect(screen.getByLabelText("Your CV")).toHaveAccessibleDescription(
      expect.stringContaining("Upload a PDF or DOCX file."),
    );
  });

  it("asks for consent only when a LinkedIn PDF is attached, and requires it", async () => {
    const bodies = captureJobs();
    const { user } = renderForm();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();

    await fillRequired(user);
    await user.upload(screen.getByLabelText("LinkedIn profile PDF (optional)"), pdf("in.pdf"));
    const consent = screen.getByRole("checkbox", { name: /processes this LinkedIn PDF/ });
    expect(consent).not.toBeChecked();
    await user.click(next());

    expect(consent).toHaveFocus();
    expect(consent).toHaveAccessibleDescription(
      "Confirm that we may process your LinkedIn PDF, or remove it.",
    );
    expect(bodies).toHaveLength(0);

    await user.click(screen.getAllByRole("button", { name: "Remove file" })[1] as HTMLElement);
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("disables submit while sending and sends only once", async () => {
    let release: () => void = () => undefined;
    let calls = 0;
    server.use(
      http.post(jobsUrl, async () => {
        calls += 1;
        await new Promise<void>((resolve) => (release = resolve));
        return HttpResponse.json(fixtures.createJobResponse, { status: 202 });
      }),
    );
    const { user, onSubmitted } = renderForm();
    await fillRequired(user);
    await toDesign(user);

    await user.click(submit());
    const button = await screen.findByRole("button", { name: /Build my site/, busy: true });
    expect(button).toBeDisabled();
    await user.click(button);
    await waitFor(() => expect(calls).toBe(1));

    release();
    await waitFor(() => expect(onSubmitted).toHaveBeenCalledTimes(1));
    expect(calls).toBe(1);
  });

  it("shows 413 on the CV field", async () => {
    server.use(...scenarioHandlers["file-too-large"]);
    const { user } = renderForm();
    await fillRequired(user);
    await toDesign(user);
    await user.click(submit());

    const cv = screen.getByLabelText("Your CV");
    await waitFor(() =>
      expect(cv).toHaveAccessibleDescription(
        expect.stringContaining("This file is too large. The limit is 10 MB."),
      ),
    );
    expect(cv).toHaveFocus();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows 415 on the CV field", async () => {
    server.use(...scenarioHandlers["unsupported-file-type"]);
    const { user } = renderForm();
    await fillRequired(user);
    await toDesign(user);
    await user.click(submit());

    await waitFor(() =>
      expect(screen.getByLabelText("Your CV")).toHaveAccessibleDescription(
        expect.stringContaining("We could not read this file as a PDF or DOCX."),
      ),
    );
  });

  it("shows 422 details on their fields", async () => {
    server.use(...scenarioHandlers["validation-error"]);
    const { user } = renderForm();
    await fillRequired(user);
    await toDesign(user);
    await user.click(submit());

    const github = screen.getByLabelText("GitHub (optional)");
    await waitFor(() =>
      expect(github).toHaveAccessibleDescription(
        expect.stringContaining("This is not a valid GitHub username."),
      ),
    );
    expect(github).toHaveFocus();
  });

  it("shows other errors in a banner with the request id, and clears it on resubmit", async () => {
    server.use(
      http.post(jobsUrl, () => errorResponse(500, "INTERNAL_ERROR", "Something went wrong.")),
    );
    const { user } = renderForm();
    await fillRequired(user);
    await toDesign(user);
    await user.click(submit());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Something went wrong.");
    expect(alert).toHaveTextContent(/Request ID: req-mock-\d+/);

    server.resetHandlers();
    await user.click(submit());
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  });

  it("can be filled in and sent with the keyboard only", async () => {
    const bodies = captureJobs();
    const { user, onSubmitted } = renderForm();

    // The file inputs are reachable by Tab; the browser's file picker is outside the test.
    await user.tab();
    expect(screen.getByLabelText("Your CV")).toHaveFocus();
    await user.upload(screen.getByLabelText("Your CV"), pdf());
    await user.tab(); // Remove file
    await user.tab();
    expect(screen.getByLabelText("GitHub (optional)")).toHaveFocus();
    await user.keyboard("octocat");
    await user.tab();
    expect(screen.getByLabelText("LinkedIn profile PDF (optional)")).toHaveFocus();
    await user.tab();
    expect(next()).toHaveFocus();
    await user.keyboard("{Enter}");

    await waitFor(() => expect(screen.getByRole("radio", { name: "Classic" })).toBeChecked());
    await user.tab();
    expect(screen.getByRole("button", { name: "Back to your sources" })).toHaveFocus();
    await user.tab();
    expect(submit()).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("button", { name: "Previous template" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("radio", { name: "Classic" })).toHaveFocus();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("radio", { name: "Minimal" })).toBeChecked();
    await user.tab({ shift: true });
    await user.tab({ shift: true });
    expect(submit()).toHaveFocus();
    await user.keyboard("{Enter}");

    await waitFor(() => expect(onSubmitted).toHaveBeenCalledWith("job-456"));
    expect(bodies[0]?.get("githubUsername")).toBe("octocat");
    expect(bodies[0]?.get("templateId")).toBe("minimal");
  });

  it("keeps what was entered when going back from the design step", async () => {
    const { user } = renderForm();
    await fillRequired(user);
    await user.type(screen.getByLabelText("GitHub (optional)"), "octocat");
    await toDesign(user);
    await user.click(screen.getByRole("button", { name: "Next template" }));
    expect(screen.getByRole("radio", { name: "Minimal" })).toBeChecked();

    await user.click(screen.getByRole("button", { name: "Back to your sources" }));
    expect(screen.getByLabelText("GitHub (optional)")).toHaveValue("octocat");
    expect(screen.getByText("cv.pdf")).toBeInTheDocument();

    await user.click(next());
    expect(await screen.findByRole("radio", { name: "Minimal" })).toBeChecked();
  });
});
