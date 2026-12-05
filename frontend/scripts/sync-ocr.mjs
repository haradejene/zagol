#!/usr/bin/env node
// Self-hosts the on-device OCR files (F3, FR-DET-10) under public/models/ocr/, copied from pinned
// npm packages (integrity-checked by the lockfile). Nothing is fetched from a CDN at run time
// (frontend CLAUDE.md rule 2). Output is git-ignored; `predev` and `prebuild` run this script.
//
//   tesseract.js/dist/worker.min.js                     -> worker.min.js
//   tesseract.js-core/tesseract-core{,-simd,-relaxedsimd}-lstm.wasm.js -> core/
//   @tesseract.js-data/{amh,tir,eng}/4.0.0_best_int/*.gz -> lang/
//
// Same languages as the server OCR (Backend app/ai/ocr.py: amh+tir+eng). LSTM-only engine.

import { copyFileSync, existsSync, mkdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const nm = join(root, "node_modules");
const out = join(root, "public/models/ocr");
export const OCR_LANGS = ["amh", "tir", "eng"];

const files = [
  [join(nm, "tesseract.js/dist/worker.min.js"), join(out, "worker.min.js")],
  ...["", "-simd", "-relaxedsimd"].map((v) => [
    join(nm, `tesseract.js-core/tesseract-core${v}-lstm.wasm.js`),
    join(out, `core/tesseract-core${v}-lstm.wasm.js`),
  ]),
  ...OCR_LANGS.map((l) => [
    join(nm, `@tesseract.js-data/${l}/4.0.0_best_int/${l}.traineddata.gz`),
    join(out, `lang/${l}.traineddata.gz`),
  ]),
];

let copied = 0;
for (const [from, to] of files) {
  if (!existsSync(from)) {
    console.error(`OCR file missing: ${from}. Run npm install.`);
    process.exit(1);
  }
  const same =
    existsSync(to) &&
    statSync(to).size === statSync(from).size &&
    readFileSync(to).equals(readFileSync(from));
  if (!same) {
    mkdirSync(dirname(to), { recursive: true });
    copyFileSync(from, to);
    copied++;
  }
}
console.log(`OCR files ready in public/models/ocr (${copied} updated).`);
