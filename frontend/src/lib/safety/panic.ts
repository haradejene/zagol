/**
 * Panic wipe (FR-SAF-5). Signs out every device (best effort, works offline), then clears
 * everything this origin keeps on the device: keys in memory, localStorage, sessionStorage,
 * IndexedDB, Cache Storage, readable cookies and the service worker. The encrypted copy on the
 * server stays and opens again with her account and PIN.
 */

import { clearEvidenceDraft } from "@/lib/detector/evidenceDraft";
import { panicLogout } from "@/lib/api/auth";
import { clearLegacyAuthCookies } from "@/lib/auth/session";
import { clearUnlockedVaultKeys } from "@/lib/crypto";

const SERVER_TIMEOUT_MS = 3_000;

async function bestEffort(task: () => Promise<unknown>): Promise<void> {
  try {
    await task();
  } catch {
    // Offline or blocked: the local wipe still completes.
  }
}

/** Resolves once deleted, or after a short wait if a connection still blocks it (it completes later). */
function deleteDatabase(name: string): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, 1_500);
    const req = indexedDB.deleteDatabase(name);
    req.onsuccess = req.onerror = () => {
      clearTimeout(timer);
      resolve();
    };
  });
}

export interface PanicResult {
  /** False when the server could not be reached (offline): other devices stay signed in. */
  serverSignedOut: boolean;
}

export async function panicWipe(): Promise<PanicResult> {
  // Keys first: nothing sensitive survives even if a later step throws.
  clearUnlockedVaultKeys();
  clearEvidenceDraft();

  let serverSignedOut = false;
  await bestEffort(async () => {
    await Promise.race([
      panicLogout().then(() => {
        serverSignedOut = true;
      }),
      new Promise((_, reject) => setTimeout(() => reject(new Error("timeout")), SERVER_TIMEOUT_MS)),
    ]);
  });

  await bestEffort(async () => localStorage.clear());
  await bestEffort(async () => sessionStorage.clear());
  // Service worker before IndexedDB: its open connections would block the deletes.
  await bestEffort(async () => {
    for (const reg of await navigator.serviceWorker.getRegistrations()) await reg.unregister();
  });
  await bestEffort(async () => {
    for (const name of await caches.keys()) await caches.delete(name);
  });
  await bestEffort(async () => {
    const dbs = (await indexedDB.databases?.()) ?? [];
    await Promise.all(dbs.map((db) => (db.name ? deleteDatabase(db.name) : undefined)));
  });
  await bestEffort(async () => {
    clearLegacyAuthCookies();
    for (const part of document.cookie.split(";")) {
      const name = part.split("=")[0]?.trim();
      if (name) document.cookie = `${name}=; path=/; max-age=0`;
    }
  });
  return { serverSignedOut };
}
