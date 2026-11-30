import type { Meta, StoryObj } from "@storybook/react-vite";
import { Stepper } from "./Stepper.tsx";

const meta = {
  title: "Components/Stepper",
  component: Stepper,
  args: {
    steps: [
      { label: "Upload", status: "done" },
      { label: "Choose template", status: "active" },
      { label: "Preview", status: "pending" },
      { label: "Publish", status: "pending" },
    ],
  },
} satisfies Meta<typeof Stepper>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Active: Story = {};

export const Pending: Story = {
  args: {
    steps: [
      { label: "Upload", status: "pending" },
      { label: "Choose template", status: "pending" },
      { label: "Preview", status: "pending" },
    ],
  },
};

export const Done: Story = {
  args: {
    steps: [
      { label: "Upload", status: "done" },
      { label: "Choose template", status: "done" },
      { label: "Preview", status: "done" },
    ],
  },
};

export const Failed: Story = {
  args: {
    steps: [
      { label: "Upload", status: "done" },
      { label: "Choose template", status: "failed" },
      { label: "Preview", status: "pending" },
    ],
  },
};
