import type { RenderDraftInput, SiteTemplate, TemplateManifest } from "../src";

export const classicManifest: TemplateManifest = {
  id: "classic",
  version: "1.0.0",
  name: "Classic",
  description: "Single-page layout with a sticky header.",
  thumbnail: "thumbnail.webp",
  layout: "single-page",
  sections: {
    required: ["HERO", "ABOUT"],
    optional: ["EXPERIENCE", "EDUCATION", "SKILLS", "PROJECTS", "CONTACT"],
  },
  order: ["HERO", "ABOUT", "EXPERIENCE", "PROJECTS", "SKILLS", "EDUCATION", "CONTACT"],
  limits: {
    PROJECTS: { maxItems: 6 },
    SKILLS: { maxItems: 20 },
    EXPERIENCE: { maxItems: 8 },
  },
  themeOptions: {
    accent: ["#2563eb", "#16a34a", "#dc2626"],
  },
};

export const classicCss = [
  "body{font-family:system-ui,sans-serif;line-height:1.6;margin:0;color:#111827;}",
  ".pf-site{max-width:760px;margin:0 auto;padding:2rem 1.25rem;}",
].join("\n");

export const classicTemplate: SiteTemplate = {
  manifest: classicManifest,
  css: classicCss,
};

/** Full fixture matching `contracts/examples/website-draft.json` (Alex Popescu). */
export const fullDraft: RenderDraftInput = {
  schemaVersion: 1,
  websiteId: "website-456",
  profileId: "profile-456",
  templateId: "classic",
  templateVersion: "1.0.0",
  status: "PREVIEW_READY",
  content: {
    sections: [
      {
        id: "hero",
        type: "HERO",
        data: {
          title: "Alex Popescu",
          subtitle: "Software Engineering Student",
          links: [
            {
              label: "GitHub",
              url: "https://github.com/alex-popescu-dev",
            },
            {
              label: "LinkedIn",
              url: "https://www.linkedin.com/in/alex-popescu-example",
            },
          ],
        },
      },
      {
        id: "about",
        type: "ABOUT",
        data: {
          text: "Computer Science student with hands-on backend experience in Java, now exploring AI systems.",
          location: "Cluj-Napoca, Romania",
        },
      },
      {
        id: "experience",
        type: "EXPERIENCE",
        data: {
          items: [
            {
              company: "Example Company",
              position: "Software Developer Intern",
              description: "Developed backend APIs in Java for an internal reporting tool.",
              startDate: "2026-07",
              endDate: "2026-09",
              isCurrent: false,
            },
          ],
        },
      },
      {
        id: "projects",
        type: "PROJECTS",
        data: {
          items: [
            {
              name: "portfolio-api",
              description: "Backend API for managing portfolio information.",
              url: "https://github.com/alex-popescu-dev/portfolio-api",
              technologies: ["Java", "Maven", "Docker"],
            },
          ],
        },
      },
      {
        id: "skills",
        type: "SKILLS",
        data: {
          items: ["Java", "Python", "PostgreSQL", "Spring Boot", "Docker"],
          groups: [
            {
              label: "Languages",
              items: ["Java", "Python"],
            },
            {
              label: "Tools",
              items: ["PostgreSQL", "Spring Boot", "Docker"],
            },
          ],
        },
      },
      {
        id: "education",
        type: "EDUCATION",
        data: {
          items: [
            {
              institution: "Example University",
              degree: "Bachelor's Degree",
              fieldOfStudy: "Computer Science",
              startDate: "2024",
              endDate: "2027",
            },
          ],
        },
      },
      {
        id: "contact",
        type: "CONTACT",
        data: {
          email: "alex@example.com",
          links: [
            {
              label: "GitHub",
              url: "https://github.com/alex-popescu-dev",
            },
          ],
        },
      },
    ],
  },
};

/** Minimal fixture containing only the template's required sections and required fields. */
export const minimalDraft: RenderDraftInput = {
  schemaVersion: 1,
  content: {
    sections: [
      {
        id: "hero",
        type: "HERO",
        data: {
          title: "Alex Popescu",
        },
      },
      {
        id: "about",
        type: "ABOUT",
        data: {
          text: "Software engineering student focused on reliable web systems.",
        },
      },
    ],
  },
};

/** Very long strings, Unicode characters, and HTML metacharacters that must render escaped. */
export const longTextDraft: RenderDraftInput = {
  schemaVersion: 1,
  content: {
    sections: [
      {
        id: "hero",
        type: "HERO",
        data: {
          title:
            "Alexandru-Ștefan Popescu-Ionescu — Principal Distributed Systems & Platform Reliability Engineer",
          subtitle:
            "Building resilient cloud infrastructure, deterministic data pipelines, & developer platforms across Europe & North America (<v1.0>)",
          links: [
            {
              label: "Personal Website & Engineering Notes (Read More ->)",
              url: "https://alex-popescu.example.com/notes/distributed-systems-and-resilience",
            },
          ],
        },
      },
      {
        id: "about",
        type: "ABOUT",
        data: {
          text:
            "Experienced systems architect specializing in multi-region event-driven services, strict schema contracts, and accessible static web publishing. " +
            "Previously led core backend reliability initiatives involving PostgreSQL partitioning, SQS dead-letter queue recovery, and deterministic document extraction pipelines across high-throughput environments & strict compliance boundaries.",
          location: "Cluj-Napoca, Transylvania, Romania (UTC+2 / Europe/Bucharest)",
        },
      },
      {
        id: "experience",
        type: "EXPERIENCE",
        data: {
          items: [
            {
              company:
                "Global Cloud Infrastructure & Distributed Platform Systems Corporation Ltd.",
              position:
                "Senior Staff Software Architect — Observability, Edge Routing & Static Asset Delivery",
              description:
                "Designed and operated a multi-tenant publishing pipeline handling thousands of deployments per hour with zero-downtime CloudFront routing, strict HMAC verification, and automated schema validation across TypeScript & Python microservices.",
              startDate: "2020-01-15",
              isCurrent: true,
            },
          ],
        },
      },
      {
        id: "projects",
        type: "PROJECTS",
        data: {
          items: [
            {
              name: "deterministic-static-portfolio-compiler-and-contract-validator-suite",
              description:
                "A high-assurance static site renderer that preserves plain-text escaping (`<`, `>`, `&`, quotes) and guarantees byte-for-byte parity between browser preview frames and Node worker builds.",
              url: "https://github.com/alex-popescu-dev/deterministic-static-portfolio-compiler-and-contract-validator-suite",
              technologies: ["TypeScript", "React 19", "Node.js 22", "JSON Schema Draft 2020-12"],
            },
          ],
        },
      },
    ],
  },
};

/** Exact maximum item counts allowed by `classicManifest.limits`. */
export const maxItemsDraft: RenderDraftInput = {
  schemaVersion: 1,
  content: {
    sections: [
      {
        id: "hero",
        type: "HERO",
        data: {
          title: "Alex Popescu",
          subtitle: "Full-Stack & Systems Engineer",
        },
      },
      {
        id: "about",
        type: "ABOUT",
        data: {
          text: "Engineer with breadth across backend services, cloud infrastructure, and UI architecture.",
        },
      },
      {
        id: "experience",
        type: "EXPERIENCE",
        data: {
          items: Array.from({ length: 8 }, (_, idx) => ({
            company: `Company ${idx + 1}`,
            position: `Engineer Role ${idx + 1}`,
            description: `Delivered milestone ${idx + 1} with automated testing.`,
            startDate: `${2018 + idx}-01`,
            endDate: `${2018 + idx}-12`,
            isCurrent: false,
          })),
        },
      },
      {
        id: "projects",
        type: "PROJECTS",
        data: {
          items: Array.from({ length: 6 }, (_, idx) => ({
            name: `project-${idx + 1}`,
            description: `Open-source project number ${idx + 1}.`,
            url: `https://github.com/alex-popescu-dev/project-${idx + 1}`,
            technologies: ["TypeScript", "Python"],
          })),
        },
      },
      {
        id: "skills",
        type: "SKILLS",
        data: {
          items: Array.from({ length: 20 }, (_, idx) => `Skill ${idx + 1}`),
        },
      },
    ],
  },
};

/** Exceeds `classicManifest.limits` so defensive truncation can be verified. */
export const overLimitDraft: RenderDraftInput = {
  schemaVersion: 1,
  content: {
    sections: [
      {
        id: "hero",
        type: "HERO",
        data: { title: "Alex Popescu" },
      },
      {
        id: "about",
        type: "ABOUT",
        data: { text: "Testing limits truncation." },
      },
      {
        id: "experience",
        type: "EXPERIENCE",
        data: {
          items: Array.from({ length: 10 }, (_, idx) => ({
            company: `Company ${idx + 1}`,
            position: `Role ${idx + 1}`,
            startDate: "2024",
          })),
        },
      },
      {
        id: "projects",
        type: "PROJECTS",
        data: {
          items: Array.from({ length: 8 }, (_, idx) => ({
            name: `project-${idx + 1}`,
          })),
        },
      },
      {
        id: "skills",
        type: "SKILLS",
        data: {
          items: Array.from({ length: 24 }, (_, idx) => `Skill ${idx + 1}`),
          groups: [
            {
              label: "Core",
              items: Array.from({ length: 12 }, (_, idx) => `Core ${idx + 1}`),
            },
            {
              label: "Extra",
              items: Array.from({ length: 12 }, (_, idx) => `Extra ${idx + 1}`),
            },
          ],
        },
      },
    ],
  },
};

/** Untrusted XSS and unsafe URL fixture; scripts and dangerous URLs must never execute or link. */
export const maliciousDraft: RenderDraftInput = {
  schemaVersion: 1,
  content: {
    sections: [
      {
        id: 'hero" onmouseover="alert(1)',
        type: "HERO",
        data: {
          title: 'Alex <script>alert("xss")</script> Popescu',
          subtitle: '<img src="x" onerror="alert(1)" /> Engineer',
          links: [
            { label: "Bad JS", url: "javascript:alert(1)" },
            { label: "Bad Upper", url: "JAVASCRIPT:alert(2)" },
            { label: "Bad Control", url: "java\tscript:alert(3)" },
            { label: "Bad Data", url: "data:text/html,<script>alert(4)</script>" },
            { label: "Bad VB", url: "vbscript:msgbox(5)" },
            { label: "Bad HTTP", url: "http://insecure.example.com" },
            { label: "Bad ProtoRel", url: "//evil.example.com/phish" },
            { label: "Safe GitHub", url: "https://github.com/alex-popescu-dev" },
          ],
        },
      },
      {
        id: "about",
        type: "ABOUT",
        data: {
          text: 'Hello <b>world</b> & <svg onload="alert(1)"> test',
          location: "</style><script>alert(1)</script>",
        },
      },
      {
        id: "experience",
        type: "EXPERIENCE",
        data: {
          items: [
            {
              company: "<iframe src='javascript:alert(1)'></iframe>",
              position: 'Dev" onclick="alert(1)',
              description: "Used <script>fetch('https://evil.example')</script> safely as text.",
              startDate: "2025-01",
            },
          ],
        },
      },
      {
        id: "projects",
        type: "PROJECTS",
        data: {
          items: [
            {
              name: "<script>bad()</script> Project",
              description: "Link must be dropped completely.",
              url: "javascript:alert('project')",
              technologies: ["<script>alert(1)</script>"],
            },
            {
              name: "Safe Project",
              url: "https://example.com/safe",
            },
          ],
        },
      },
      {
        id: "skills",
        type: "SKILLS",
        data: {
          items: ['<script>alert("skill")</script>', "TypeScript"],
        },
      },
      {
        id: "education",
        type: "EDUCATION",
        data: {
          items: [
            {
              institution: "<marquee>Uni</marquee>",
              degree: "<script>deg</script>",
              fieldOfStudy: "CS & <Security>",
              startDate: "2023",
            },
          ],
        },
      },
      {
        id: "contact",
        type: "CONTACT",
        data: {
          email: "alex@example.com",
          phone: "<script>123</script>",
          links: [
            { label: "Unsafe Mail", url: "mailto:<script>@evil.com" },
            { label: "Safe Mail", url: "mailto:hello@example.com" },
            { label: "Bad Data", url: "data:text/plain;base64,SGk=" },
          ],
        },
      },
    ],
  },
};

/** Draft with an unknown section type (`TESTIMONIALS`) and draft order differing from manifest order. */
export const unknownSectionDraft: RenderDraftInput = {
  schemaVersion: 1,
  content: {
    sections: [
      {
        id: "contact",
        type: "CONTACT",
        data: {
          email: "alex@example.com",
        },
      },
      {
        id: "testimonials",
        type: "TESTIMONIALS",
        data: {
          items: [{ author: "Someone", quote: "Great engineer" }],
        },
      },
      {
        id: "about",
        type: "ABOUT",
        data: {
          text: "About text comes before contact in manifest order.",
        },
      },
      {
        id: "hero",
        type: "HERO",
        data: {
          title: "Alex Popescu",
        },
      },
    ],
  },
};
