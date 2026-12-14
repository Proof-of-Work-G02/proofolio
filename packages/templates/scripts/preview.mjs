import { mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const templatesDir = resolve(import.meta.dirname, "..");
const repositoryRoot = resolve(templatesDir, "../..");
const rendererPath = resolve(
  repositoryRoot,
  "packages",
  "site-renderer",
  "dist",
  "index.js",
);
const fixturePath = resolve(
  repositoryRoot,
  "contracts",
  "examples",
  "website-draft.json",
);
const outputDir = resolve(
  repositoryRoot,
  "apps",
  "frontend",
  "public",
  "template-previews",
);
const { renderSite } = await import(pathToFileURL(rendererPath).href);
const draft = JSON.parse(readFileSync(fixturePath, "utf8"));
let count = 0;

for (const templateEntry of readdirSync(templatesDir, {
  withFileTypes: true,
})) {
  if (!templateEntry.isDirectory() || templateEntry.name === "scripts")
    continue;
  const templateDir = join(templatesDir, templateEntry.name);

  for (const versionEntry of readdirSync(templateDir, {
    withFileTypes: true,
  })) {
    if (
      !versionEntry.isDirectory() ||
      !/^\d+\.\d+\.\d+$/.test(versionEntry.name)
    )
      continue;

    const versionDir = join(templateDir, versionEntry.name);
    const template = {
      manifest: JSON.parse(
        readFileSync(join(versionDir, "template.json"), "utf8"),
      ),
      css: readFileSync(join(versionDir, "theme.css"), "utf8"),
    };
    const html = renderSite({ draft, template, mode: "preview" }).html;
    const destinationDir = join(outputDir, templateEntry.name);
    mkdirSync(destinationDir, { recursive: true });
    const destination = join(destinationDir, `${versionEntry.name}.html`);
    writeFileSync(destination, html, "utf8");
    console.log(`Rendered ${relative(repositoryRoot, destination)}`);
    count += 1;
  }
}

if (count === 0)
  throw new Error("No versioned templates were found to preview.");
