# @proofolio/site-renderer

Owner: Frontend team (`FE-28`).

Shared portfolio renderer used by both the frontend preview (`apps/frontend`, `FE-30`) and the Node static publish worker (`services/render-worker`, `FE-33`).

## Exports

- `renderSite({ draft, template, mode, stylesheetHref?, inlineCss? })` — renders static markup via `renderToStaticMarkup` and returns `{ html, bodyHtml, css, warnings }`.
  - `mode: "preview" | "publish"`. `bodyHtml` is byte-identical across both modes so preview and published output always match (`renderer-parity`).
  - `warnings` reports skipped unknown/unsupported sections, dropped unsafe URLs, truncated item lists, empty omitted sections, and missing required sections in `preview` mode (`[]` in `publish` mode).
  - Preview chrome (Draft banner, warnings panel) is rendered outside the portfolio iframe by the caller.
- `<Site draft={draft} template={template} mode={mode} />` — React component tree sharing the exact same section resolution and sanitization pipeline.
- Default accessible section components (`HeroSection`, `AboutSection`, `ExperienceSection`, `EducationSection`, `SkillsSection`, `ProjectsSection`, `ContactSection`) and `defaultSectionComponents`, customizable per template via `template.components`.

## Safety & Contract Rules

- **Plain text only:** React escapes all text fields; no HTML or Markdown interpretation and no `dangerouslySetInnerHTML`.
- **URL allowlist:** Only `https:` and `mailto:` URLs are rendered; `javascript:`, `data:`, `vbscript:`, `http:`, protocol-relative URLs, and control-character-obfuscated URLs are dropped.
- **No client-side JavaScript:** Rendered documents contain zero `<script>` tags or inline event handlers.
- **Manifest-driven structure:** Visible sections come from `template.manifest.sections`, section order comes from `template.manifest.order`, and item lists are capped at `template.manifest.limits[type].maxItems`.

## Scripts

```sh
npm run lint
npm run typecheck
npm test
npm run build
```
