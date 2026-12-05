#!/usr/bin/env node
// Builds the offline content pack from the backend's reviewed content (single source of truth):
//   Backend/data/templates/<lang>/*.yaml  -> public/content/templates.<lang>.json
//   Backend/data/advocate/referrals.yaml  -> public/content/helplines.json
//   Backend/data/kb/*.md                  -> public/content/kb.json
//   Backend/models/client/lexicon.json    -> public/content/lexicon.json (on-device rules, F3)
//   Backend/models/client/vectors.json    -> tests/fixtures/detector/vectors.json (parity, synthetic)
//   Backend/models/stage1/*               -> tests/fixtures/detector/stage1-latest.json (parity)
//   Backend/models/stage1/signing_key.pub -> src/lib/detector/pinnedKey.generated.ts (dev key)
// Output is deterministic (no timestamps), so `--check` can fail CI when the pack is stale.
// Helplines and guidance text must never be hard-coded in the UI (frontend CLAUDE.md rule 8).

import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parse } from "yaml";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..");
const dataDir = resolve(root, "../Backend/data");
const modelsDir = resolve(root, "../Backend/models");
const outDir = resolve(root, "public/content");
const LANGS = ["en", "am", "om", "ti"];
const check = process.argv.includes("--check");

function readYaml(path) {
  return parse(readFileSync(path, "utf8")) ?? {};
}

/** Templates: { namespace: { key: { text, needsNativeReview, audioId? } } }. */
function buildTemplates(lang) {
  const dir = join(dataDir, "templates", lang);
  const out = {};
  if (!existsSync(dir)) return out;
  for (const file of readdirSync(dir).filter((f) => f.endsWith(".yaml")).sort()) {
    const ns = file.replace(/\.yaml$/, "");
    const raw = readYaml(join(dir, file));
    const entries = {};
    for (const key of Object.keys(raw).sort()) {
      const value = raw[key];
      if (typeof value === "string") {
        entries[key] = { text: value, needsNativeReview: lang !== "en" };
      } else if (value && typeof value.text === "string") {
        entries[key] = {
          text: value.text,
          // Non-English text stays flagged unless the backend explicitly cleared it.
          needsNativeReview: lang === "en" ? Boolean(value.needs_native_review) : value.needs_native_review !== false,
          ...(value.audio_id ? { audioId: value.audio_id } : {}),
        };
      }
    }
    if (Object.keys(entries).length > 0) out[ns] = entries;
  }
  return out;
}

function buildHelplines() {
  const raw = readYaml(join(dataDir, "advocate", "referrals.yaml"));
  const allowed = new Set(["helpline", "police", "legal_aid"]);
  return (raw.entries ?? [])
    .filter((e) => allowed.has(e.kind))
    .map((e) => ({
      id: e.id,
      name: e.name,
      kind: e.kind,
      contact: String(e.contact),
      tel: String(e.contact).replace(/[^\d+]/g, ""),
      languages: e.languages ?? [],
      verified: Boolean(e.verified),
      source: e.source ?? null,
    }));
}

/** KB articles: front matter + markdown body. */
function buildKb() {
  const dir = join(dataDir, "kb");
  return readdirSync(dir)
    .filter((f) => f.endsWith(".md"))
    .sort()
    .map((file) => {
      const src = readFileSync(join(dir, file), "utf8").replace(/\r\n/g, "\n");
      const match = src.match(/^---\n([\s\S]*?)\n---\n?([\s\S]*)$/);
      const meta = match ? parse(match[1]) : {};
      return {
        id: meta.id ?? file.replace(/\.md$/, ""),
        title: meta.title ?? file,
        language: meta.language ?? "en",
        source: meta.source ?? null,
        lastUpdated: meta.last_updated ? String(meta.last_updated) : null,
        audience: meta.audience ?? null,
        verifiedBy: meta.verified_by ?? null,
        needsNativeReview: Boolean(meta.needs_native_review),
        body: (match ? match[2] : src).trim(),
      };
    });
}

const files = {};
for (const lang of LANGS) files[`templates.${lang}.json`] = buildTemplates(lang);
files["helplines.json"] = buildHelplines();
files["kb.json"] = buildKb();
files["lexicon.json"] = JSON.parse(readFileSync(join(modelsDir, "client", "lexicon.json"), "utf8"));

const serialised = Object.fromEntries(
  Object.entries(files).map(([name, data]) => [name, `${JSON.stringify(data, null, 2)}\n`]),
);
const version = createHash("sha256")
  .update(Object.keys(serialised).sort().map((k) => `${k}:${serialised[k]}`).join(""))
  .digest("hex")
  .slice(0, 16);
serialised["manifest.json"] = `${JSON.stringify(
  { version, languages: LANGS, files: Object.keys(files).sort() },
  null,
  2,
)}\n`;

// Detector parity fixtures and the pinned Stage-1 key live outside the public pack.
const STAGE1_FILES = ["vocab.json", "idf.json", "coef.json", "intercept.json", "calibration.json", "golden_vectors.json"];
function buildStage1Latest() {
  const dir = join(modelsDir, "stage1");
  const pub = readFileSync(join(dir, "signing_key.pub"), "ascii").trim();
  const files = Object.fromEntries(STAGE1_FILES.map((n) => [n, readFileSync(join(dir, n), "utf8")]));
  return {
    manifest: readFileSync(join(dir, "manifest.json"), "utf8"),
    signature: readFileSync(join(dir, "manifest.sig"), "ascii").trim(),
    key_id: createHash("sha256").update(Buffer.from(pub, "base64")).digest("hex").slice(0, 16),
    files,
  };
}
const devKey = readFileSync(join(modelsDir, "stage1", "signing_key.pub"), "ascii").trim();
const extra = {
  [join(root, "tests/fixtures/detector/vectors.json")]: readFileSync(join(modelsDir, "client", "vectors.json"), "utf8"),
  [join(root, "tests/fixtures/detector/stage1-latest.json")]: `${JSON.stringify(buildStage1Latest())}\n`,
  [join(root, "src/lib/detector/pinnedKey.generated.ts")]: [
    "// Generated by scripts/sync-content.mjs from Backend/models/stage1/signing_key.pub. Do not edit.",
    "// Development signing key. Production builds pin their own key with NEXT_PUBLIC_STAGE1_PUBLIC_KEY.",
    `export const DEV_STAGE1_PUBLIC_KEY = ${JSON.stringify(devKey)};`,
    "",
  ].join("\n"),
};
for (const [name, body] of Object.entries(serialised)) extra[join(outDir, name)] = body;

if (check) {
  const stale = Object.entries(extra).filter(([path, body]) => {
    return !existsSync(path) || readFileSync(path, "utf8") !== body;
  });
  if (stale.length > 0) {
    console.error(`Content pack is stale: ${stale.map(([n]) => n).join(", ")}. Run npm run sync:content.`);
    process.exit(1);
  }
  console.log(`Content pack up to date (version ${version}).`);
} else {
  for (const [path, body] of Object.entries(extra)) {
    mkdirSync(dirname(path), { recursive: true });
    writeFileSync(path, body);
  }
  console.log(`Content pack written to public/content (version ${version}).`);
}
