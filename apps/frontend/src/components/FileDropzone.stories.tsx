import type { Meta, StoryObj } from "@storybook/react-vite";
import { FileDropzone } from "./FileDropzone.tsx";

const meta = {
  title: "Components/FileDropzone",
  component: FileDropzone,
  args: {
    label: "Upload a file",
    onFileSelect: () => undefined,
  },
} satisfies Meta<typeof FileDropzone>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Empty: Story = {
  args: {},
};

export const WithHint: Story = {
  args: { hint: "Choose a file to upload." },
};

export const Error: Story = {
  args: { error: "This file could not be uploaded. Try another file." },
};

export const SelectedFile: Story = {
  render: (args) => (
    <FileDropzone
      {...args}
      file={new File(["portfolio"], "portfolio.pdf", { type: "application/pdf" })}
    />
  ),
};

export const Dragging: Story = {
  play: async ({ canvasElement }) => {
    const dropzone = canvasElement.querySelector(".file-dropzone");
    if (!dropzone) throw new globalThis.Error("Missing file drop area");

    dropzone.dispatchEvent(new Event("dragenter", { bubbles: true }));
  },
};

export const Disabled: Story = {
  args: { disabled: true },
};
