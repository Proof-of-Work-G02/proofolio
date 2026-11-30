import type { Preview } from "@storybook/react-vite";
import "../src/styles/tokens.css";
import "../src/styles/components.css";

const preview: Preview = {
  parameters: {
    a11y: {
      test: "error",
      config: {
        rules: [{ id: "region", enabled: false }],
      },
    },
  },
};

export default preview;
