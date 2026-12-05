/**
 * Offline evidence queue (FR-CHN-1, slice F4).
 *
 * When she saves evidence without a connection, the item is sealed first (in memory, with her
 * public key) and only the ciphertext and the same metadata the server would get are kept in
 * IndexedDB `zagol-outbox`. No key, plaintext or sender in clear is ever written here
 * (CLAUDE.md rule 3). Items upload, in order, when she is back online. Unlocking still needs a
 * connection (decision 2026-12-04); a panic wipe deletes this queue with every other database.
 *
 * Queued items carry no `expected_seq`, so they append after whatever reached the server first.
 */
import { ApiError, uploadEncryptedItem } from "@/lib/api";
import type { SealedItemPackage } from "@/lib/crypto";

const DB_NAME = "zagol-outbox";
const STORE = "items";

export interface OutboxEntry {
  itemId: string;
  caseId: string;
  userId: string;
  metadata: Omit<SealedItemPackage["metadata"], "expected_seq">;
  ciphertext: ArrayBuffer;
  queuedAt: number;
  /** Set when the server refused the item (not a network problem); she can retry or discard. */
  refused?: string;
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE, { keyPath: "itemId" });
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function tx<T>(mode: IDBTransactionMode, run: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await openDb();
  try {
    return await new Promise<T>((resolve, reject) => {
      const t = db.transaction(STORE, mode);
      const req = run(t.objectStore(STORE));
      t.oncomplete = () => resolve(req.result);
      t.onerror = () => reject(t.error);
      t.onabort = () => reject(t.error);
    });
  } finally {
    db.close();
  }
}

/** True when an upload failed because the server could not be reached. */
export function isNetworkFailure(err: unknown): boolean {
  if (typeof navigator !== "undefined" && navigator.onLine === false) return true;
  if (err instanceof ApiError) return err.status >= 502 && err.status <= 504;
  return err instanceof TypeError; // fetch() rejects with TypeError when offline
}

export async function enqueueSealedItem(caseId: string, userId: string, sealed: SealedItemPackage): Promise<void> {
  const { expected_seq: _ignored, ...metadata } = sealed.metadata;
  void _ignored;
  const entry: OutboxEntry = {
    itemId: metadata.item_id,
    caseId,
    userId,
    metadata,
    ciphertext: await sealed.ciphertextBlob.arrayBuffer(),
    queuedAt: Date.now(),
  };
  await tx("readwrite", (s) => s.put(entry));
  notify();
}

export async function listOutbox(userId?: string): Promise<OutboxEntry[]> {
  if (typeof indexedDB === "undefined") return [];
  const all = await tx<OutboxEntry[]>("readonly", (s) => s.getAll() as IDBRequest<OutboxEntry[]>);
  return all.filter((e) => !userId || e.userId === userId).sort((a, b) => a.queuedAt - b.queuedAt);
}

export async function discardOutboxEntry(itemId: string): Promise<void> {
  await tx("readwrite", (s) => s.delete(itemId));
  notify();
}

let flushing: Promise<{ sent: number; waiting: number }> | null = null;

/** Uploads queued items in order. Stops at the first network failure; marks refused items. */
export function flushOutbox(userId: string): Promise<{ sent: number; waiting: number }> {
  flushing ??= (async () => {
    let sent = 0;
    try {
      for (const e of await listOutbox(userId)) {
        if (e.refused) continue;
        try {
          await uploadEncryptedItem(e.caseId, {
            ciphertextBlob: new Blob([e.ciphertext], { type: "application/octet-stream" }),
            metadata: e.metadata,
          });
          await tx("readwrite", (s) => s.delete(e.itemId));
          sent++;
        } catch (err) {
          if (isNetworkFailure(err)) break;
          // Already uploaded (a retry after a lost response) counts as sent.
          if (err instanceof ApiError && err.status === 409 && err.code === "duplicate_item") {
            await tx("readwrite", (s) => s.delete(e.itemId));
            sent++;
            continue;
          }
          const reason = err instanceof ApiError ? err.code : "upload_failed";
          await tx("readwrite", (s) => s.put({ ...e, refused: reason }));
        }
      }
    } finally {
      flushing = null;
    }
    const waiting = (await listOutbox(userId)).length;
    if (sent) notify();
    return { sent, waiting };
  })();
  return flushing;
}

// Tiny change feed so screens can refresh their "waiting to upload" count.
const listeners = new Set<() => void>();
export function subscribeOutbox(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
function notify() {
  listeners.forEach((l) => l());
}
