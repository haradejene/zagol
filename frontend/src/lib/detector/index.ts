/**
 * On-device detector (slice F3, FR-DET-8). The message never leaves the device for a quick check.
 *
 * - Lexicon: bundled with the app (content pack, `public/content/lexicon.json`).
 * - Stage-1 model: `GET /api/v1/models/stage1/latest`, verified against the pinned key, kept in
 *   Cache Storage under `/models/stage1/latest` (model data only, never user content). Every load
 *   re-verifies it, so a tampered cache entry is refused. Offline, the cached copy is used.
 * - No verified model: rules only, and the result says so (`sourcesUsed`).
 */
import lexiconJson from "../../../public/content/lexicon.json";
import { API_BASE_URL } from "@/lib/api/client";
import { detectOnDevice, type DeviceDetectResult } from "./detect";
import { DEV_STAGE1_PUBLIC_KEY } from "./pinnedKey.generated";
import { compileLexicon, type Lexicon, type LexiconJson } from "./rules";
import { loadVerifiedModel, type Stage1Latest, type Stage1Model } from "./stage1";

export type { DeviceDetectResult } from "./detect";

export const MODEL_CACHE = "zagol-models-v1";
export const MODEL_CACHE_KEY = "/models/stage1/latest";
const FETCH_TIMEOUT_MS = 6_000;

const pinnedKey = () => process.env.NEXT_PUBLIC_STAGE1_PUBLIC_KEY || DEV_STAGE1_PUBLIC_KEY;

let lexicon: Lexicon | null = null;
function getLexicon(): Lexicon {
  lexicon ??= compileLexicon(lexiconJson as LexiconJson);
  return lexicon;
}

async function fromCache(): Promise<Stage1Model | null> {
  if (typeof caches === "undefined") return null;
  try {
    const hit = await (await caches.open(MODEL_CACHE)).match(MODEL_CACHE_KEY);
    if (!hit) return null;
    return await loadVerifiedModel((await hit.json()) as Stage1Latest, pinnedKey());
  } catch {
    return null; // missing, unreadable or failed verification: never used
  }
}

async function fromNetwork(): Promise<Stage1Model | null> {
  if (typeof navigator !== "undefined" && navigator.onLine === false) return null;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), FETCH_TIMEOUT_MS);
  try {
    const res = await fetch(`${API_BASE_URL}/models/stage1/latest`, {
      credentials: "omit",
      cache: "no-store",
      signal: ctrl.signal,
    });
    if (!res.ok) return null;
    const body = await res.text();
    const model = await loadVerifiedModel(JSON.parse(body) as Stage1Latest, pinnedKey());
    if (typeof caches !== "undefined") {
      await (await caches.open(MODEL_CACHE)).put(
        MODEL_CACHE_KEY,
        new Response(body, { headers: { "Content-Type": "application/json" } }),
      );
    }
    return model;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

let modelPromise: Promise<Stage1Model | null> | null = null;

/** The verified Stage-1 model, or null (rules only). Cached copy first, then refresh once. */
export function getStage1Model(): Promise<Stage1Model | null> {
  modelPromise ??= (async () => {
    const cached = await fromCache();
    if (cached) {
      // Refresh in the background; a newer verified model replaces this one next time.
      void fromNetwork().then((fresh) => {
        if (fresh && fresh.version !== cached.version) modelPromise = Promise.resolve(fresh);
      });
      return cached;
    }
    const fresh = await fromNetwork();
    if (!fresh) modelPromise = null; // try again on the next check
    return fresh;
  })();
  return modelPromise;
}

/** Quick check on the device. Never sends or stores the text. */
export async function checkOnDevice(text: string): Promise<DeviceDetectResult> {
  const model = await getStage1Model();
  return detectOnDevice(text, getLexicon(), model);
}
