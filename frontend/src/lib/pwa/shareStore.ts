/**
 * In-memory hand-off for Web Share Target payloads (FR-SHR-1/2).
 *
 * The service worker receives the shared POST, keeps the payload here under a random one-time
 * id and redirects to `/dashboard/share-target?sid=<id>`. The page takes it with postMessage.
 * Shared text never travels in a URL, history entry, storage or log (CLAUDE.md rule 3).
 * A payload can be taken once; unclaimed payloads expire.
 */

export interface SharedPayload {
  title: string;
  text: string;
  url: string;
  files: File[];
}

export const SHARE_TAKE_MESSAGE = "zagol:share-take";
export const SHARE_TTL_MS = 5 * 60 * 1000;

interface Entry {
  payload: SharedPayload;
  expiresAt: number;
}

export class ShareStore {
  private readonly entries = new Map<string, Entry>();

  constructor(
    private readonly now: () => number = () => Date.now(),
    private readonly newId: () => string = () => crypto.randomUUID(),
    private readonly ttlMs: number = SHARE_TTL_MS,
  ) {}

  put(payload: SharedPayload): string {
    this.sweep();
    const id = this.newId();
    this.entries.set(id, { payload, expiresAt: this.now() + this.ttlMs });
    return id;
  }

  /** Returns the payload once, then forgets it. */
  take(id: string): SharedPayload | null {
    this.sweep();
    const entry = this.entries.get(id);
    this.entries.delete(id);
    return entry ? entry.payload : null;
  }

  get size(): number {
    this.sweep();
    return this.entries.size;
  }

  private sweep(): void {
    const t = this.now();
    for (const [id, entry] of this.entries) {
      if (entry.expiresAt <= t) this.entries.delete(id);
    }
  }
}

/** Field name of shared files, as declared in `public/manifest.json` (`share_target.params.files`). */
export const SHARE_FILES_FIELD = "media";

/** Reads a share-target POST body into a payload. Unknown fields are ignored. */
export async function payloadFromFormData(form: FormData): Promise<SharedPayload> {
  const files = form
    .getAll(SHARE_FILES_FIELD)
    .filter((v): v is File => typeof v === "object" && v !== null && "arrayBuffer" in v);
  return {
    title: String(form.get("title") ?? ""),
    text: String(form.get("text") ?? ""),
    url: String(form.get("url") ?? ""),
    files,
  };
}

export function isShareId(value: string | null): value is string {
  return (
    value !== null &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)
  );
}
