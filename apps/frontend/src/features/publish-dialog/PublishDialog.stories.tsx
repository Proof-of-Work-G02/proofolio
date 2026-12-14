import type { PublishResponse, WebsiteListResponse } from "@proofolio/contract-types";
import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, fn, userEvent, within } from "storybook/test";
import { ApiError } from "../../api/index.ts";
import { PublishDialog, type PublishClient } from "./PublishDialog.tsx";

const websites: WebsiteListResponse = {
  websites: [
    {
      websiteId: "website-456",
      jobId: "job-456",
      status: "PREVIEW_READY",
      templateId: "classic",
      createdAt: "2026-11-17T14:33:00Z",
      updatedAt: "2026-11-17T14:35:00Z",
    },
  ],
};

function makeClient(overrides: Partial<PublishClient> = {}): PublishClient {
  return {
    publishWebsite: async (_websiteId, { slug }): Promise<PublishResponse> => ({
      websiteId: "website-456",
      slug,
      status: "PUBLISHED",
      url: `https://${slug}.ourdomain.com`,
    }),
    listWebsites: async () => websites,
    getJob: () => new Promise(() => undefined),
    ...overrides,
  };
}

const meta = {
  title: "Features/PublishDialog",
  component: PublishDialog,
  args: {
    websiteId: "website-456",
    initialJobId: "job-456",
    onClose: fn(),
    client: makeClient(),
  },
} satisfies Meta<typeof PublishDialog>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.type(canvas.getByLabelText("Site address"), "alex-popescu");
    await expect(canvas.getByText("alex-popescu.ourdomain.com")).toBeInTheDocument();
  },
};

export const SlugTaken: Story = {
  args: {
    initialSlug: "alex-popescu",
    client: makeClient({
      publishWebsite: async () => {
        throw new ApiError({
          status: 409,
          code: "SLUG_TAKEN",
          message: "The requested subdomain is unavailable.",
          requestId: "req-taken",
        });
      },
    }),
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(canvas.getByRole("button", { name: /^Publish$/ }));
    await expect(
      await canvas.findByText("Address already taken. Try another one."),
    ).toBeInTheDocument();
  },
};

export const SlugConflict: Story = {
  args: {
    initialSlug: "alex-new",
    client: makeClient({
      publishWebsite: async () => {
        throw new ApiError({
          status: 409,
          code: "SLUG_CONFLICT",
          message: "This website already has a different slug.",
          requestId: "req-conflict",
        });
      },
    }),
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(canvas.getByRole("button", { name: /^Publish$/ }));
    await expect(await canvas.findByRole("alert")).toHaveTextContent(
      "already published under another address",
    );
  },
};

let serverAttempts = 0;

export const ServerErrorWithRetry: Story = {
  args: {
    initialSlug: "alex-popescu",
    client: makeClient({
      publishWebsite: async (_websiteId, { slug }) => {
        serverAttempts += 1;
        if (serverAttempts === 1) {
          throw new ApiError({
            status: 500,
            code: "INTERNAL_ERROR",
            message: "Server error",
            requestId: "req-500",
          });
        }
        return {
          websiteId: "website-456",
          slug,
          status: "PUBLISHED",
          url: `https://${slug}.ourdomain.com`,
        };
      },
    }),
  },
  play: async ({ canvasElement }) => {
    serverAttempts = 0;
    const canvas = within(canvasElement);
    await userEvent.click(canvas.getByRole("button", { name: /^Publish$/ }));
    await expect(await canvas.findByRole("button", { name: "Retry" })).toBeInTheDocument();
    await userEvent.click(canvas.getByRole("button", { name: "Retry" }));
    await expect(
      await canvas.findByRole("link", { name: "https://alex-popescu.ourdomain.com" }),
    ).toBeInTheDocument();
  },
};

export const Publishing: Story = {
  args: {
    initialSlug: "alex-popescu",
    client: makeClient({
      publishWebsite: async (_websiteId, { slug }) => ({
        websiteId: "website-456",
        slug,
        status: "PUBLISHING",
      }),
    }),
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(canvas.getByRole("button", { name: /^Publish$/ }));
    await expect(await canvas.findByRole("status")).toHaveTextContent("Publishing...");
  },
};

export const Published: Story = {
  args: { initialSlug: "alex-popescu" },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(canvas.getByRole("button", { name: /^Publish$/ }));
    await expect(
      await canvas.findByRole("link", { name: "https://alex-popescu.ourdomain.com" }),
    ).toBeInTheDocument();
    await expect(canvas.getByRole("button", { name: "Copy" })).toBeInTheDocument();
  },
};

export const PublishFailed: Story = {
  args: {
    initialSlug: "alex-popescu",
    client: makeClient({
      publishWebsite: async (_websiteId, { slug }) => ({
        websiteId: "website-456",
        slug,
        status: "PUBLISHING",
      }),
      getJob: async () => ({
        jobId: "job-456",
        status: "PREVIEW_READY",
        tasks: [{ taskId: "task-cv", sourceType: "CV", status: "COMPLETED" }],
        warnings: [],
        websiteId: "website-456",
        error: {
          code: "PUBLISH_ASSET_ERROR",
          message: "We couldn't upload your website files.",
          stage: "WEBSITE_PUBLISHING",
          retryable: true,
        },
      }),
    }),
  },
};
