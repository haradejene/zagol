/**
 * Stage-1 classifier for the browser, following `Backend/docs/STAGE1_INFERENCE.md`
 * (reference: `Backend/app/ai/stage1.py`). Parity: `golden_vectors.json` within 1e-3.
 *
 * A model is used only after its manifest signature (Ed25519, pinned key) and every file's
 * sha256 and size have been checked, and only when its normalization version matches ours.
 */
import sodium from "libsodium-wrappers-sumo";
import { NORMALIZATION_VERSION } from "./normalize";

export interface Stage1Latest {
  manifest: string;
  signature: string;
  key_id: string;
  files: Record<string, string>;
}

export interface Stage1Manifest {
  version: string;
  classes: string[];
  analyzer: string;
  ngram_range: [number, number];
  normalization_version: string;
  lexicon_version: string;
  sha256: string;
  files: Record<string, { sha256: string; size: number }>;
  training_data?: { draft?: boolean; source?: string };
}

export interface Stage1Result {
  probabilities: Record<string, number>;
  flagged: string[];
  safe: number;
  raw: number[];
  version: string;
}

export class Stage1Error extends Error {}

const enc = new TextEncoder();

async function sha256Hex(data: Uint8Array): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", data as BufferSource);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

function b64(s: string): Uint8Array {
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export async function keyId(publicKeyB64: string): Promise<string> {
  return (await sha256Hex(b64(publicKeyB64))).slice(0, 16);
}

/** Steps 1.2 to 1.5 of the contract. Throws Stage1Error on any mismatch. */
export async function verifyLatest(latest: Stage1Latest, publicKeyB64: string): Promise<Stage1Manifest> {
  await sodium.ready;
  let ok = false;
  try {
    ok = sodium.crypto_sign_verify_detached(b64(latest.signature), enc.encode(latest.manifest), b64(publicKeyB64));
  } catch {
    ok = false;
  }
  if (!ok) throw new Stage1Error("manifest signature invalid");
  const m = JSON.parse(latest.manifest) as Stage1Manifest;
  for (const [name, meta] of Object.entries(m.files)) {
    const text = latest.files[name];
    if (typeof text !== "string") throw new Stage1Error(`${name}: missing`);
    const bytes = enc.encode(text);
    if (bytes.length !== meta.size || (await sha256Hex(bytes)) !== meta.sha256) {
      throw new Stage1Error(`${name}: hash mismatch`);
    }
  }
  const lines = Object.keys(m.files)
    .sort()
    .map((n) => `${n}:${m.files[n].sha256}\n`)
    .join("");
  if ((await sha256Hex(enc.encode(lines))) !== m.sha256) throw new Stage1Error("bundle digest mismatch");
  if (m.normalization_version !== NORMALIZATION_VERSION) throw new Stage1Error("normalization version differs");
  if (m.analyzer !== "char_wb_v1") throw new Stage1Error("unknown analyzer");
  return m;
}

export function charWbNgrams(norm: string, lo = 2, hi = 5): string[] {
  const out: string[] = [];
  for (const word of norm.split(" ")) {
    if (!word) continue;
    const w = Array.from(` ${word} `);
    for (let n = lo; n <= hi; n++) {
      if (w.length < n) break;
      for (let i = 0; i + n <= w.length; i++) out.push(w.slice(i, i + n).join(""));
    }
  }
  return out;
}

export function sigmoid(x: number): number {
  if (x >= 0) return 1 / (1 + Math.exp(-x));
  const e = Math.exp(x);
  return e / (1 + e);
}

export class Stage1Model {
  readonly version: string;
  readonly classes: string[];
  readonly lexiconVersion: string;
  readonly draft: boolean;
  private readonly index: Map<string, number>;
  private readonly idf: Float64Array;
  private readonly weights: Float64Array[];
  private readonly ruleFeatures: string[];
  private readonly ruleWeights: number[][];
  private readonly intercept: number[];
  private readonly a: number[];
  private readonly b: number[];
  private readonly thresholds: number[];
  private readonly range: [number, number];

  constructor(manifest: Stage1Manifest, files: Record<string, string>) {
    const vocab = (JSON.parse(files["vocab.json"]) as { ngrams: string[] }).ngrams;
    const idf = (JSON.parse(files["idf.json"]) as { idf: number[] }).idf;
    const coef = JSON.parse(files["coef.json"]) as {
      n_features: number;
      classes: string[];
      q_b64: string;
      scale: number[];
      rule_features: string[];
      rule_coef: number[][];
    };
    const intercept = (JSON.parse(files["intercept.json"]) as { intercept: number[] }).intercept;
    const cal = JSON.parse(files["calibration.json"]) as { a: number[]; b: number[]; thresholds: number[] };
    const n = vocab.length;
    if (coef.n_features !== n || idf.length !== n || coef.classes.join() !== manifest.classes.join()) {
      throw new Stage1Error("artifact shapes disagree");
    }
    const q = b64(coef.q_b64);
    if (q.length !== n * manifest.classes.length) throw new Stage1Error("coef size mismatch");
    const signed = new Int8Array(q.buffer, q.byteOffset, q.length);
    this.version = manifest.version;
    this.classes = manifest.classes;
    this.lexiconVersion = manifest.lexicon_version;
    this.draft = Boolean(manifest.training_data?.draft);
    this.range = manifest.ngram_range;
    this.index = new Map(vocab.map((g, i) => [g, i]));
    this.idf = Float64Array.from(idf);
    this.weights = manifest.classes.map((_, c) => {
      const row = new Float64Array(n);
      for (let i = 0; i < n; i++) row[i] = signed[c * n + i] * coef.scale[c];
      return row;
    });
    this.ruleFeatures = coef.rule_features;
    this.ruleWeights = coef.rule_coef;
    this.intercept = intercept;
    this.a = cal.a;
    this.b = cal.b;
    this.thresholds = cal.thresholds;
  }

  /** Sparse L2-normalized TF-IDF, ascending feature index. */
  tfidf(norm: string): Array<[number, number]> {
    const counts = new Map<number, number>();
    for (const g of charWbNgrams(norm, this.range[0], this.range[1])) {
      const i = this.index.get(g);
      if (i !== undefined) counts.set(i, (counts.get(i) ?? 0) + 1);
    }
    const vec = [...counts]
      .sort((x, y) => x[0] - y[0])
      .map(([i, c]): [number, number] => [i, (1 + Math.log(c)) * this.idf[i]]);
    let sq = 0;
    for (const [, v] of vec) sq += v * v;
    const len = Math.sqrt(sq);
    return len > 0 ? vec.map(([i, v]) => [i, v / len]) : [];
  }

  scores(norm: string, ruleCodes: ReadonlySet<string>): number[] {
    const x = this.tfidf(norm);
    const flags = this.ruleFeatures.map((r) => (ruleCodes.has(r) ? 1 : 0));
    return this.classes.map((_, c) => {
      const w = this.weights[c];
      let z = this.intercept[c];
      for (const [i, v] of x) z += w[i] * v;
      flags.forEach((f, r) => (z += this.ruleWeights[c][r] * f));
      return z;
    });
  }

  predict(norm: string, ruleCodes: ReadonlySet<string> = new Set()): Stage1Result {
    const raw = this.scores(norm, ruleCodes);
    const probabilities: Record<string, number> = {};
    this.classes.forEach((cls, c) => (probabilities[cls] = sigmoid(this.a[c] * raw[c] + this.b[c])));
    const flagged = this.classes.filter((cls, k) => probabilities[cls] >= this.thresholds[k]);
    const max = Math.max(0, ...Object.values(probabilities));
    return { probabilities, flagged, safe: 1 - max, raw, version: this.version };
  }
}

export async function loadVerifiedModel(latest: Stage1Latest, publicKeyB64: string): Promise<Stage1Model> {
  const manifest = await verifyLatest(latest, publicKeyB64);
  return new Stage1Model(manifest, latest.files);
}
