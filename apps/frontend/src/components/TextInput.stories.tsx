import type { Meta, StoryObj } from "@storybook/react-vite";
import { TextInput } from "./TextInput.tsx";

const meta = {
  title: "Components/TextInput",
  component: TextInput,
  args: {
    label: "Email address",
    type: "email",
    name: "email",
  },
} satisfies Meta<typeof TextInput>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {};

export const WithHint: Story = {
  args: { hint: "We will only use this to contact you about your account." },
};

export const Error: Story = {
  args: { defaultValue: "not-an-email", error: "Enter a valid email address." },
};

export const Disabled: Story = {
  args: { disabled: true },
};
