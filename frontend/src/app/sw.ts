import type { PrecacheEntry, SerwistGlobalConfig } from "serwist";
import {
  CacheFirst,
  ExpirationPlugin,
  NetworkFirst,
  NetworkOnly,
  Serwist,
  StaleWhileRevalidate,
} from "serwist";
import { classifyRequest } from "@/lib/pwa/cachePolicy";
import {
  SHARE_TAKE_MESSAGE,
  ShareStore,
  isShareId,
  payloadFromFormData,
} from "@/lib/pwa/shareStore";

declare global {
  interface WorkerGlobalScope extends SerwistGlobalConfig {
    __WB_MANIFEST: (PrecacheEntry | string)[] | undefined;
  }
}

declare const self: ServiceWorkerGlobalScope;

// ---------------------------------------------------------------- Share target (FR-SHR-1/2)
// The shared payload stays in this worker's memory and is handed to the page by postMessage.
// It never goes into the redirect URL, history, storage or logs (CLAUDE.md rule 3).
const shares = new ShareStore();
const SHARE_PATH = "/dashboard/share-target";

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "POST" || url.pathname !== SHARE_PATH) return;
  event.respondWith(
    (async () => {
      const target = new URL(SHARE_PATH, self.location.origin);
      try {
        const payload = await payloadFromFormData(await event.request.formData());
        target.searchParams.set("sid", shares.put(payload));
      } catch {
        target.searchParams.set("share_error", "1");
      }
      return Response.redirect(target.toString(), 303);
    })(),
  );
});

self.addEventListener("message", (event) => {
  const data = event.data as { type?: string; sid?: string } | null;
  if (!data || data.type !== SHARE_TAKE_MESSAGE) return;
  const port = event.ports[0];
  if (!port) return;
  const sid = data.sid ?? null;
  port.postMessage({ payload: isShareId(sid) ? shares.take(sid) : null });
});

// ---------------------------------------------------------------- Caching: allowlist only
// See src/lib/pwa/cachePolicy.ts. `/api/*` and every unlisted route are network-only.
const byClass = (wanted: string) =>
  ({ url, request, sameOrigin }: { url: URL; request: Request; sameOrigin: boolean }) =>
    classifyRequest({ url, method: request.method, sameOrigin }) === wanted;

const serwist = new Serwist({
  precacheEntries: self.__WB_MANIFEST,
  skipWaiting: true,
  clientsClaim: true,
  navigationPreload: true,
  runtimeCaching: [
    { matcher: byClass("network-only"), handler: new NetworkOnly() },
    {
      matcher: byClass("build-asset"),
      handler: new CacheFirst({
        cacheName: "zagol-build",
        plugins: [new ExpirationPlugin({ maxEntries: 256, maxAgeSeconds: 30 * 24 * 3600 })],
      }),
    },
    {
      // On-device OCR engine and language data (F3): large and fixed per package version, so
      // cache first. Bump the cache name when tesseract.js or its data packages change.
      matcher: (opts: { url: URL; request: Request; sameOrigin: boolean }) =>
        byClass("static")(opts) && opts.url.pathname.startsWith("/models/ocr/"),
      handler: new CacheFirst({
        cacheName: "zagol-ocr-7.0.0",
        plugins: [new ExpirationPlugin({ maxEntries: 16 })],
      }),
    },
    {
      matcher: byClass("static"),
      handler: new StaleWhileRevalidate({
        cacheName: "zagol-static",
        plugins: [new ExpirationPlugin({ maxEntries: 128 })],
      }),
    },
    {
      matcher: byClass("public-page"),
      handler: new NetworkFirst({
        cacheName: "zagol-public-pages",
        networkTimeoutSeconds: 4,
        plugins: [new ExpirationPlugin({ maxEntries: 32 })],
      }),
    },
  ],
});

serwist.addEventListeners();
