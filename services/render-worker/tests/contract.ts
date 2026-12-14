import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { repositoryRoot } from "./helpers";

const base = "https://proofolio.dev/contracts/schemas/http";
const ajv = new Ajv2020({ strict: true, strictRequired: false, allErrors: true });
addFormats(ajv);
const walk = (directory: string): string[] =>
  readdirSync(directory, { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory()
      ? walk(join(directory, entry.name))
      : entry.name.endsWith(".schema.json")
        ? [join(directory, entry.name)]
        : [],
  );
for (const path of walk(join(repositoryRoot, "contracts", "schemas"))) {
  ajv.addSchema(JSON.parse(readFileSync(path, "utf8")));
}

/** Throws with the schema errors when `body` does not match the contract schema. */
export function assertMatches(schema: "render-response" | "error-response", body: unknown): void {
  const validate = ajv.getSchema(`${base}/${schema}.schema.json`)!;
  if (!validate(body)) {
    throw new Error(`${schema}: ${JSON.stringify(validate.errors, null, 2)}`);
  }
}
