import type { CreateJobResponse, TemplateListResponse } from "@proofolio/contract-types";
import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, userEvent, within } from "storybook/test";
import { ApiError, type ApiClient } from "../../api/index.ts";
import { fixtures } from "../../api/mocks/fixtures.ts";
import { SourceForm } from "./SourceForm.tsx";

type Client = Pick<ApiClient, "createJob" | "listTemplates">;

// Thumbnails point at the production CDN; use inline placeholders so stories work offline.
const placeholder = (text: string) =>
  `data:image/svg+xml,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300"><rect width="400" height="300" fill="#dbe4ee"/><text x="200" y="160" font-family="sans-serif" font-size="32" text-anchor="middle" fill="#17212b">${text}</text></svg>`,
  )}`;

const templates: TemplateListResponse = {
  templates: fixtures.templateListResponse.templates.map((template) => ({
    ...template,
    thumbnailUrl: placeholder(template.name),
  })),
};

function client(createJob: () => Promise<CreateJobResponse>): Client {
  return { listTemplates: () => Promise.resolve(templates), createJob };
}

const accepted = client(() => Promise.resolve(fixtures.createJobResponse));
const pending = client(() => new Promise(() => undefined));
const failing = (status: number, code: ApiError["code"], message: string, field?: string) =>
  client(() =>
    Promise.reject(
      new ApiError({
        status,
        code,
        message,
        requestId: "req-123456",
        ...(field ? { details: [{ field, message: "This is not a valid GitHub username." }] } : {}),
      }),
    ),
  );

const meta = {
  title: "Features/SourceForm",
  component: SourceForm,
  args: { onSubmitted: () => undefined, client: accepted },
  // The form lives on the dark full-screen scene in the app; show it the same way.
  decorators: [
    (Story) => (
      <div className="page-layout page-layout--scene">
        <main className="page-layout__main">
          <div className="new-site__panel">
            <Story />
          </div>
        </main>
      </div>
    ),
  ],
} satisfies Meta<typeof SourceForm>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Fills in a CV and a GitHub link, goes on to the design step, picks Classic and submits. */
async function fillAndSubmit(canvasElement: HTMLElement) {
  const canvas = within(canvasElement);
  await userEvent.upload(
    canvas.getByLabelText("Your CV"),
    new File(["%PDF-1.7"], "cv.pdf", { type: "application/pdf" }),
  );
  await userEvent.type(canvas.getByLabelText("GitHub (optional)"), "https://github.com/octocat");
  await userEvent.click(canvas.getByRole("button", { name: "Next: choose a design" }));
  await userEvent.click(await canvas.findByRole("radio", { name: "Classic" }));
  await userEvent.click(canvas.getByRole("button", { name: /^Build my site/ }));
  return canvas;
}

export const Empty: Story = {};

export const ClientValidationErrors: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.type(canvas.getByLabelText("GitHub (optional)"), "not a user");
    await userEvent.click(canvas.getByRole("button", { name: "Next: choose a design" }));
    await expect(canvas.getByText("Add your CV.")).toBeInTheDocument();
  },
};

export const WithLinkedinConsent: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.upload(
      canvas.getByLabelText("LinkedIn profile PDF (optional)"),
      new File(["%PDF-1.7"], "linkedin.pdf", { type: "application/pdf" }),
    );
    await expect(canvas.getByRole("checkbox")).not.toBeChecked();
  },
};

export const Submitting: Story = {
  args: { client: pending },
  play: async ({ canvasElement }) => {
    const canvas = await fillAndSubmit(canvasElement);
    await expect(canvas.getByRole("button", { name: /^Build my site/ })).toBeDisabled();
  },
};

export const FileTooLarge: Story = {
  args: { client: failing(413, "FILE_TOO_LARGE", "That file is too large.") },
  play: async ({ canvasElement }) => {
    const canvas = await fillAndSubmit(canvasElement);
    await expect(await canvas.findByText(/This file is too large/)).toBeInTheDocument();
  },
};

export const ServerFieldError: Story = {
  args: {
    client: failing(422, "VALIDATION_ERROR", "Some fields need attention.", "githubUsername"),
  },
  play: async ({ canvasElement }) => {
    const canvas = await fillAndSubmit(canvasElement);
    await expect(
      await canvas.findByText("This is not a valid GitHub username."),
    ).toBeInTheDocument();
  },
};

export const ServerError: Story = {
  args: { client: failing(500, "INTERNAL_ERROR", "Something went wrong on our side.") },
  play: async ({ canvasElement }) => {
    const canvas = await fillAndSubmit(canvasElement);
    await expect(await canvas.findByRole("alert")).toHaveTextContent("req-123456");
  },
};
