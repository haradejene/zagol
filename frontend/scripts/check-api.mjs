#!/usr/bin/env node
// Fails when src/lib/api/schema.d.ts is out of date with Backend/docs/openapi.json.
// Fix with `npm run gen:api` after every backend OpenAPI export.

import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import openapiTS, { astToString } from "openapi-typescript";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const spec = pathToFileURL(resolve(root, "../Backend/docs/openapi.json"));
const target = resolve(root, "src/lib/api/schema.d.ts");

const normalise = (s) => s.replace(/\r\n/g, "\n").trim();
const fresh = normalise(astToString(await openapiTS(spec)));
const current = normalise(readFileSync(target, "utf8"));
// The CLI prepends a generated-file banner; compare the type body only.
if (!current.endsWith(fresh)) {
  console.error("src/lib/api/schema.d.ts is stale. Run `npm run gen:api`.");
  process.exit(1);
}
console.log("API types are up to date with Backend/docs/openapi.json.");
