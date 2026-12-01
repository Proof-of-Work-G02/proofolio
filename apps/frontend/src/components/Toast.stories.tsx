import type { Meta, StoryObj } from "@storybook/react-vite";
import { Toast } from "./Toast.tsx";

const meta = {
  title: "Components/Toast",
  component: Toast,
  args: {
    message: "Your changes have been saved.",
  },
} satisfies Meta<typeof Toast>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Info: Story = {
  args: { variant: "info" },
};

export const Success: Story = {
  args: { variant: "success" },
};

export const Error: Story = {
  args: { variant: "error", message: "The upload could not be completed." },
};

export const Dismissible: Story = {
  args: { onDismiss: () => undefined },
};
