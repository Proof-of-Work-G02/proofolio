import type { TemplateListResponse } from "@proofolio/contract-types";
import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { ApiError, type ApiClient } from "../../api/index.ts";
import { fixtures } from "../../api/mocks/fixtures.ts";
import { TemplatePicker, type TemplatePickerProps } from "./TemplatePicker.tsx";

type Client = Pick<ApiClient, "listTemplates">;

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

const loaded: Client = { listTemplates: () => Promise.resolve(templates) };
const empty: Client = { listTemplates: () => Promise.resolve({ templates: [] }) };
const loading: Client = { listTemplates: () => new Promise(() => undefined) };
const failing: Client = {
  listTemplates: () =>
    Promise.reject(
      new ApiError({
        status: 500,
        code: "INTERNAL_ERROR",
        message: "Something went wrong on our side.",
        requestId: "req-123456",
      }),
    ),
};

function Controlled(args: TemplatePickerProps) {
  const [value, setValue] = useState(args.value);
  return (
    <TemplatePicker
      {...args}
      value={value}
      onChange={(id) => {
        setValue(id);
        args.onChange(id);
      }}
    />
  );
}

const meta = {
  title: "Features/TemplatePicker",
  component: TemplatePicker,
  render: (args) => <Controlled {...args} />,
  args: { value: null, onChange: () => undefined, client: loaded },
} satisfies Meta<typeof TemplatePicker>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Loaded: Story = {};

export const Selected: Story = { args: { value: "classic" } };

export const WithValidationError: Story = { args: { error: "Pick a template." } };

export const Loading: Story = { args: { client: loading } };

export const Empty: Story = { args: { client: empty } };

export const LoadError: Story = { args: { client: failing } };
