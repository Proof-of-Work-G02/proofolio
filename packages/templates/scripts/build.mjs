import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import {
  copyFileSync,
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  writeFileSync,
} from "node:fs";
import { join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const templatesDir = resolve(fileURLToPath(new URL("..", import.meta.url)));
const repositoryRoot = resolve(templatesDir, "../..");
const schemasDir = join(repositoryRoot, "contracts", "schemas");
const publicTemplatesDir = join(
  repositoryRoot,
  "apps",
  "frontend",
  "public",
  "templates",
);
const manifestSchemaPath = join(
  schemasDir,
  "website",
  "template-manifest.schema.json",
);
const templateListSchemaPath = join(
  schemasDir,
  "http",
  "template-list-response.schema.json",
);
const staticOrigin = "https://static.ourdomain.com";
const semverPattern =
  /^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$/;

function walkJsonSchemas(directory) {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) return walkJsonSchemas(path);
    return entry.name.endsWith(".schema.json") ? [path] : [];
  });
}

function compareSemver(left, right) {
  const parse = (version) => {
    const match = version.match(
      /^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$/,
    );
    if (!match) throw new Error(`Invalid template version folder: ${version}`);
    return [Number(match[1]), Number(match[2]), Number(match[3]), match[4]];
  };
  const a = parse(left);
  const b = parse(right);
  for (let index = 0; index < 3; index += 1) {
    if (a[index] !== b[index]) return a[index] - b[index];
  }
  if (a[3] === b[3]) return 0;
  if (a[3] === undefined) return 1;
  if (b[3] === undefined) return -1;
  return a[3].localeCompare(b[3]);
}

function createValidators() {
  const ajv = new Ajv2020({
    strict: true,
    strictRequired: false,
    allErrors: true,
  });
  addFormats(ajv);
  for (const path of walkJsonSchemas(schemasDir)) {
    ajv.addSchema(JSON.parse(readFileSync(path, "utf8")));
  }
  const manifestSchema = JSON.parse(readFileSync(manifestSchemaPath, "utf8"));
  const templateListSchema = JSON.parse(
    readFileSync(templateListSchemaPath, "utf8"),
  );
  const validateManifest = ajv.getSchema(manifestSchema.$id);
  const validateTemplateList = ajv.getSchema(templateListSchema.$id);
  if (!validateManifest)
    throw new Error(
      `Could not compile ${relative(repositoryRoot, manifestSchemaPath)}`,
    );
  if (!validateTemplateList)
    throw new Error(
      `Could not compile ${relative(repositoryRoot, templateListSchemaPath)}`,
    );
  return { validateManifest, validateTemplateList };
}

function collectTemplates(validateManifest) {
  const templates = [];
  const ids = readdirSync(templatesDir, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && entry.name !== "scripts")
    .filter((entry) =>
      readdirSync(join(templatesDir, entry.name), { withFileTypes: true }).some(
        (version) =>
          version.isDirectory() &&
          semverPattern.test(version.name) &&
          existsSync(
            join(templatesDir, entry.name, version.name, "template.json"),
          ),
      ),
    )
    .map((entry) => entry.name)
    .sort();

  for (const id of ids) {
    const idDirectory = join(templatesDir, id);
    const versions = readdirSync(idDirectory, { withFileTypes: true })
      .filter(
        (entry) =>
          entry.isDirectory() &&
          semverPattern.test(entry.name) &&
          existsSync(join(idDirectory, entry.name, "template.json")),
      )
      .map((entry) => entry.name)
      .sort(compareSemver);

    for (const version of versions) {
      const versionDirectory = join(idDirectory, version);
      const manifestPath = join(versionDirectory, "template.json");
      const manifest = JSON.parse(readFileSync(manifestPath, "utf8"));
      if (!validateManifest(manifest)) {
        const details = validateManifest.errors
          ?.map((error) => `${error.instancePath || "/"} ${error.message}`)
          .join("; ");
        throw new Error(
          `${relative(repositoryRoot, manifestPath)}: ${details}`,
        );
      }
      if (manifest.id !== id || manifest.version !== version) {
        throw new Error(
          `${relative(repositoryRoot, manifestPath)} must match its directory (${id}/${version}).`,
        );
      }
      if (manifest.thumbnail !== "thumbnail.webp") {
        throw new Error(
          `${relative(repositoryRoot, manifestPath)} must use thumbnail.webp.`,
        );
      }

      const sourceThumbnail = join(versionDirectory, manifest.thumbnail);
      const localThumbnail = join(
        publicTemplatesDir,
        id,
        version,
        manifest.thumbnail,
      );
      mkdirSync(join(publicTemplatesDir, id, version), { recursive: true });
      copyFileSync(sourceThumbnail, localThumbnail);

      templates.push({
        id: manifest.id,
        version: manifest.version,
        name: manifest.name,
        description: manifest.description,
        thumbnailUrl: `${staticOrigin}/templates/${id}/${version}/${manifest.thumbnail}`,
        sections: manifest.sections,
      });
    }
  }

  if (templates.length === 0)
    throw new Error("No versioned template manifests were found.");
  return templates;
}

const { validateManifest, validateTemplateList } = createValidators();
const templates = collectTemplates(validateManifest);
const registry = { templates };
const registryPath = join(templatesDir, "registry.json");
if (!validateTemplateList(registry)) {
  const details = validateTemplateList.errors
    ?.map((error) => `${error.instancePath || "/"} ${error.message}`)
    .join("; ");
  throw new Error(`${relative(repositoryRoot, registryPath)}: ${details}`);
}
writeFileSync(registryPath, `${JSON.stringify(registry, null, 2)}\n`, "utf8");
console.log(
  `Generated ${relative(repositoryRoot, registryPath)} (${templates.length} versions).`,
);
