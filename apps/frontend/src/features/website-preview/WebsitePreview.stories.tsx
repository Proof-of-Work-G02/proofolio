import type { WebsitePreview as WebsitePreviewData } from "@proofolio/contract-types";
import type { Meta, StoryObj } from "@storybook/react-vite";
import { MemoryRouter } from "react-router";
import { expect, fn, userEvent, waitFor, within } from "storybook/test";
import { ApiError, type ApiClient } from "../../api/index.ts";
import { examplePreview, maliciousPreview } from "./fixtures.ts";
import { WebsitePreview } from "./WebsitePreview.tsx";

type Client = Pick<ApiClient, "getWebsitePreview">;

const answering = (answer: WebsitePreviewData | ApiError): Client => ({
  getWebsitePreview: () =>
    answer instanceof ApiError ? Promise.reject(answer) : Promise.resolve(answer),
});

const apiError = (status: number, code: ApiError["code"]) =>
  new ApiError({ status, code, message: "x", requestId: "req-123456" });

const meta = {
  title: "Features/WebsitePreview",
  component: WebsitePreview,
  decorators: [
    (Story) => (
      <MemoryRouter>
        <Story />
      </MemoryRouter>
    ),
  ],
  args: { websiteId: "website-456", client: answering(examplePreview), onPublish: fn() },
} satisfies Meta<typeof WebsitePreview>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Desktop: Story = {
  play: async ({ canvasElement, args }) => {
    const canvas = within(canvasElement);
    const frame = (await canvas.findByTitle("Website preview")) as HTMLIFrameElement;
    await expect(frame).toHaveAttribute("sandbox", "");
    // No allow-same-origin: the frame is an opaque origin, so the app can't reach in (and the
    // draft can't reach out).
    await waitFor(() => expect(frame.contentDocument).toBeNull());
    await userEvent.click(canvas.getByRole("button", { name: "Publish" }));
    await expect(args.onPublish).toHaveBeenCalledOnce();
  },
};

export const Mobile: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Mobile" }));
    await expect(canvas.getByTitle("Website preview")).toHaveAttribute("width", "390");
  },
};

/** classic 1.0.0 is not the latest version; the draft keeps the version it was made with. */
export const OlderTemplateVersion: Story = {
  args: { client: answering({ ...examplePreview, templateVersion: "1.0.0" }) },
};

export const MinimalTemplate: Story = {
  args: {
    client: answering({ ...examplePreview, templateId: "minimal", templateVersion: "1.0.0" }),
  },
};

/** Hostile content: escaped as text, unsafe links dropped and listed below the frame. */
export const MaliciousDraft: Story = {
  args: { client: answering(maliciousPreview) },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const frame = (await canvas.findByTitle("Website preview")) as HTMLIFrameElement;
    await expect(frame.getAttribute("srcdoc")).not.toMatch(/<script/i);
    await waitFor(() => expect(frame.contentDocument).toBeNull());
    await expect(document.title).not.toBe("pwned");
    await expect(
      canvas.getByRole("region", { name: "Notes about this preview" }),
    ).toBeInTheDocument();
  },
};

export const Publishing: Story = {
  args: { client: answering({ ...examplePreview, status: "PUBLISHING" }) },
};

export const PublishNotWiredYet: Story = {
  render: ({ websiteId, client }) => (
    <WebsitePreview websiteId={websiteId} {...(client ? { client } : {})} />
  ),
};

export const Loading: Story = {
  args: { client: { getWebsitePreview: () => new Promise<never>(() => {}) } },
};

export const NotFound: Story = {
  args: { client: answering(apiError(404, "NOT_FOUND")) },
};

export const NoAccess: Story = {
  args: { client: answering(apiError(403, "FORBIDDEN")) },
};

export const NotReady: Story = {
  args: { client: answering(apiError(409, "NOT_READY")) },
};

export const UnknownTemplateVersion: Story = {
  args: { client: answering({ ...examplePreview, templateVersion: "9.9.9" }) },
};
