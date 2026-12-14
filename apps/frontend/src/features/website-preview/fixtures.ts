import type { WebsitePreview } from "@proofolio/contract-types";
import { fixtures } from "../../api/mocks/fixtures.ts";

/** The contract example (classic 1.0.0, PREVIEW_READY). */
export const examplePreview: WebsitePreview = fixtures.websitePreview;

/**
 * A hostile draft: markup and script in every text field and unsafe URLs. The renderer must
 * escape or drop all of it, and the sandboxed frame must not run anything even if it didn't.
 */
export const maliciousPreview: WebsitePreview = {
  ...examplePreview,
  websiteId: "website-evil",
  content: {
    sections: [
      {
        id: "hero",
        type: "HERO",
        data: {
          title: 'Alex <script>parent.document.title="pwned"</script> Popescu',
          subtitle: '<img src="x" onerror="alert(1)" /> Engineer',
          links: [
            { label: "Bad JS", url: "javascript:alert(1)" },
            { label: "Bad Data", url: "data:text/html,<script>alert(2)</script>" },
            { label: "Safe GitHub", url: "https://github.com/alex-popescu-dev" },
          ],
        },
      },
      {
        id: "about",
        type: "ABOUT",
        data: {
          text: 'Hello <svg onload="alert(1)"> and </style><script>alert(3)</script>',
        },
      },
      {
        id: "projects",
        type: "PROJECTS",
        data: {
          items: [
            {
              name: "<script>steal(document.cookie)</script> Project",
              url: "javascript:alert('project')",
              technologies: ["<script>alert(4)</script>"],
            },
          ],
        },
      },
    ],
  },
};
