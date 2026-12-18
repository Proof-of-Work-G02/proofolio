import type { WebsiteListResponse } from "@proofolio/contract-types";
import type { Meta, StoryObj } from "@storybook/react-vite";
import { MemoryRouter } from "react-router";
import { expect, within } from "storybook/test";
import { ApiError } from "../../api/index.ts";
import { fixtures } from "../../api/mocks/fixtures.ts";
import { MySites } from "./MySites.tsx";
import type { MySitesClient } from "./useMySites.ts";

const answering = (websites: WebsiteListResponse | ApiError): MySitesClient => ({
  listWebsites: () =>
    websites instanceof ApiError ? Promise.reject(websites) : Promise.resolve(websites),
  listTemplates: () => Promise.resolve(fixtures.templateListResponse),
  unpublishWebsite: (websiteId) =>
    Promise.resolve({ websiteId, slug: "alex-popescu", status: "PREVIEW_READY" }),
  deleteWebsite: () => Promise.resolve(),
});

const meta = {
  title: "Features/MySites",
  component: MySites,
  decorators: [
    (Story) => (
      <MemoryRouter>
        {/* My sites lives on the dark full-screen scene in the app; show it the same way. */}
        <div className="page-layout page-layout--scene">
          <main className="page-layout__main">
            <div className="sites-page">
              <Story />
            </div>
          </main>
        </div>
      </MemoryRouter>
    ),
  ],
} satisfies Meta<typeof MySites>;

export default meta;
type Story = StoryObj<typeof meta>;

/** One card per website status. */
export const AllStatuses: Story = {
  args: { client: answering(fixtures.websiteListAllStatuses) },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await expect(await canvas.findAllByRole("listitem")).toHaveLength(7);
  },
};

export const Empty: Story = {
  args: { client: answering({ websites: [] }) },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await expect(await canvas.findByRole("link", { name: "Create your site" })).toBeVisible();
  },
};

export const LoadFailed: Story = {
  args: {
    client: answering(
      new ApiError({
        status: 500,
        code: "INTERNAL_ERROR",
        message: "Something went wrong.",
        requestId: "req-123456",
      }),
    ),
  },
};
