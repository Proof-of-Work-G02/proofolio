import type { JobStatusResponse } from "@proofolio/contract-types";
import type { Meta, StoryObj } from "@storybook/react-vite";
import { MemoryRouter } from "react-router";
import { expect, userEvent, within } from "storybook/test";
import { ApiError, type ApiClient } from "../../api/index.ts";
import { JobProgress } from "./JobProgress.tsx";

type Client = Pick<ApiClient, "getJob" | "retryJob">;

const tasks = (
  cv: "PENDING" | "COMPLETED" | "FAILED",
  github?: "PENDING" | "COMPLETED" | "FAILED",
  linkedin?: "PENDING" | "COMPLETED" | "FAILED",
): JobStatusResponse["tasks"] => [
  { taskId: "task-cv", sourceType: "CV", status: cv },
  ...(github ? [{ taskId: "task-gh", sourceType: "GITHUB" as const, status: github }] : []),
  ...(linkedin ? [{ taskId: "task-li", sourceType: "LINKEDIN" as const, status: linkedin }] : []),
];

const job = (extra: Partial<JobStatusResponse> & Pick<JobStatusResponse, "status">) =>
  ({ jobId: "job-456", tasks: tasks("PENDING"), warnings: [], ...extra }) as JobStatusResponse;

const answering = (answer: JobStatusResponse | ApiError, retry?: JobStatusResponse): Client => ({
  getJob: () => (answer instanceof ApiError ? Promise.reject(answer) : Promise.resolve(answer)),
  retryJob: () =>
    retry
      ? Promise.resolve(retry)
      : Promise.reject(
          new ApiError({
            status: 409,
            code: "JOB_NOT_RETRYABLE",
            message: "x",
            requestId: "req-123456",
          }),
        ),
});

const githubWarning = {
  sourceType: "GITHUB" as const,
  errorCode: "SOURCE_NOT_FOUND" as const,
  message: "The GitHub user could not be found.",
};

const meta = {
  title: "Features/JobProgress",
  component: JobProgress,
  decorators: [
    (Story) => (
      <MemoryRouter>
        <Story />
      </MemoryRouter>
    ),
  ],
  args: { jobId: "job-456", client: answering(job({ status: "QUEUED" })) },
} satisfies Meta<typeof JobProgress>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Loading: Story = {
  args: {
    client: { getJob: () => new Promise(() => undefined), retryJob: () => Promise.reject() },
  },
};

export const Queued: Story = {
  args: { client: answering(job({ status: "QUEUED", tasks: tasks("PENDING", "PENDING") })) },
};

export const ProcessingWithWarning: Story = {
  args: {
    client: answering(
      job({
        status: "PROCESSING",
        tasks: tasks("PENDING", "FAILED", "COMPLETED"),
        warnings: [githubWarning],
      }),
    ),
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await expect(
      await canvas.findByText(
        "We couldn't find that GitHub profile. Your site is built without it.",
      ),
    ).toBeInTheDocument();
  },
};

export const Generating: Story = {
  args: {
    client: answering(job({ status: "GENERATING", tasks: tasks("COMPLETED", "COMPLETED") })),
  },
};

export const PreviewReady: Story = {
  args: {
    client: answering(
      job({
        status: "PREVIEW_READY",
        tasks: tasks("COMPLETED", "FAILED"),
        warnings: [githubWarning],
        websiteId: "website-456",
      }),
    ),
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await expect(await canvas.findByRole("link", { name: "Open preview" })).toBeInTheDocument();
  },
};

export const Published: Story = {
  args: {
    client: answering(
      job({
        status: "PUBLISHED",
        tasks: tasks("COMPLETED"),
        websiteId: "website-456",
        slug: "alex-popescu",
        url: "https://alex-popescu.example.com",
      }),
    ),
  },
};

const failedRetryable = job({
  status: "FAILED",
  tasks: tasks("FAILED"),
  error: {
    code: "STORAGE_ERROR",
    message: "We could not process your CV.",
    stage: "CV_EXTRACTION",
    retryable: true,
  },
});

export const FailedRetryable: Story = {
  args: { client: answering(failedRetryable, job({ status: "PROCESSING" })) },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Retry" }));
    await expect(await canvas.findByRole("status")).toBeInTheDocument();
  },
};

export const RetryRefused: Story = {
  args: { client: answering(failedRetryable) },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Retry" }));
    await expect(
      await canvas.findByText("This job can't be retried any more."),
    ).toBeInTheDocument();
  },
};

export const FailedNotRetryable: Story = {
  args: {
    client: answering(
      job({
        status: "FAILED",
        tasks: tasks("FAILED"),
        error: {
          code: "SOURCE_UNREADABLE",
          message: "We could not read your CV.",
          stage: "CV_EXTRACTION",
          retryable: false,
        },
      }),
    ),
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await expect(await canvas.findByRole("link", { name: "Start over" })).toBeInTheDocument();
  },
};

export const NotFound: Story = {
  args: {
    client: answering(
      new ApiError({ status: 404, code: "NOT_FOUND", message: "x", requestId: "req-123456" }),
    ),
  },
};
