import type { Meta, StoryObj } from "@storybook/react-vite";
import { ErrorBanner } from "./ErrorBanner.tsx";

const meta = {
  title: "Components/ErrorBanner",
  component: ErrorBanner,
  args: {
    message: "We could not load your website. Please try again.",
  },
} satisfies Meta<typeof ErrorBanner>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Message: Story = {};

export const WithRequestId: Story = {
  args: { requestId: "req-123456" },
};
