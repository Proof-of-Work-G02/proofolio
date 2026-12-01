import type { Meta, StoryObj } from "@storybook/react-vite";
import { PageLayout } from "./PageLayout.tsx";

const meta = {
  title: "Components/PageLayout",
  component: PageLayout,
  args: {
    logo: <a href="/">Proofolio</a>,
    children: <h1>Create your website</h1>,
  },
} satisfies Meta<typeof PageLayout>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {};

export const WithLogout: Story = {
  args: { logoutAction: <button type="button">Log out</button> },
};
