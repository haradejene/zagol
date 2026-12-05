import { expect, type Page } from "@playwright/test";

/** Synthetic marker text. If it shows up anywhere persistent, plaintext leaked. */
export const CANARY = "ZAGOL-CANARY-7f3a9c";

/** Records every request; fails on anything that is not same-origin (CLAUDE.md rule 2). */
export function watchNetwork(page: Page, baseURL: string) {
  const origin = new URL(baseURL).origin;
  const urls: string[] = [];
  page.on("request", (req) => urls.push(req.url()));
  return {
    urls,
    assertClean() {
      const foreign = urls.filter(
        (u) => !u.startsWith("data:") && !u.startsWith("blob:") && new URL(u).origin !== origin,
      );
      expect(foreign, "cross-origin requests").toEqual([]);
      expect(urls.filter((u) => u.includes(CANARY)), "canary in a URL").toEqual([]);
    },
  };
}

interface StorageDump {
  localStorageKeys: string[];
  localStorage: string;
  sessionStorage: string;
  indexedDb: string;
  cacheUrls: string[];
  cacheBodies: string;
  href: string;
}

/** Reads everything the browser keeps for this origin. */
export async function dumpStorage(page: Page): Promise<StorageDump> {
  return page.evaluate(async () => {
    const ls = Object.keys(localStorage);
    const dbs: string[] = [];
    for (const info of (await indexedDB.databases?.()) ?? []) {
      if (!info.name) continue;
      // A database still being deleted (panic wipe) blocks open(): treat it as empty.
      const db = await new Promise<IDBDatabase | null>((res) => {
        const timer = setTimeout(() => res(null), 3_000);
        const r = indexedDB.open(info.name!);
        r.onsuccess = () => {
          clearTimeout(timer);
          res(r.result);
        };
        r.onerror = () => {
          clearTimeout(timer);
          res(null);
        };
      });
      if (!db) continue;
      for (const store of Array.from(db.objectStoreNames)) {
        const rows = await new Promise<unknown[]>((res) => {
          const r = db.transaction(store).objectStore(store).getAll();
          r.onsuccess = () => res(r.result);
          r.onerror = () => res([]);
        });
        dbs.push(`${info.name}/${store}:${JSON.stringify(rows)}`);
      }
      db.close();
    }
    const cacheUrls: string[] = [];
    const bodies: string[] = [];
    for (const name of await caches.keys()) {
      const cache = await caches.open(name);
      for (const req of await cache.keys()) {
        cacheUrls.push(req.url);
        const res = await cache.match(req);
        const type = res?.headers.get("content-type") ?? "";
        if (res && /text|json|javascript/.test(type)) bodies.push(await res.text());
      }
    }
    return {
      localStorageKeys: ls,
      localStorage: JSON.stringify({ ...localStorage }),
      sessionStorage: JSON.stringify({ ...sessionStorage }),
      indexedDb: dbs.join("\n"),
      cacheUrls,
      cacheBodies: bodies.join("\n"),
      href: location.href,
    };
  });
}

/** Storage audit (CLAUDE.md rules 3 and 4). */
export async function assertNothingPersisted(page: Page) {
  const s = await dumpStorage(page);
  expect(s.localStorageKeys.filter((k) => k !== "zagol_locale"), "localStorage keys").toEqual([]);
  for (const [where, text] of [
    ["localStorage", s.localStorage],
    ["sessionStorage", s.sessionStorage],
    ["IndexedDB", s.indexedDb],
    ["Cache Storage", s.cacheBodies],
    ["URL", s.href],
  ] as const) {
    expect(text.includes(CANARY), `canary found in ${where}`).toBe(false);
  }
  const apiCached = s.cacheUrls.filter((u) => new URL(u).pathname.startsWith("/api"));
  expect(apiCached, "API responses in Cache Storage").toEqual([]);
  const privateCached = s.cacheUrls.filter((u) => /^\/(dashboard|admin)/.test(new URL(u).pathname));
  expect(privateCached, "signed-in pages in Cache Storage").toEqual([]);
}

/** Waits until the service worker controls the page (production build only). */
export async function waitForServiceWorker(page: Page) {
  await page.evaluate(() => navigator.serviceWorker.ready);
  if (!(await page.evaluate(() => Boolean(navigator.serviceWorker.controller)))) {
    await page.reload();
    await page.waitForFunction(() => Boolean(navigator.serviceWorker.controller));
  }
}
