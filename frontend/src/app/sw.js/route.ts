// Serves the service worker at /sw.js, built during `next build`.
//
// The worker used to be written to public/sw.js by a second step after `next build`. Hosts that
// package the site inside `next build` (Vercel with Next 16) never saw that file, so /sw.js was a
// 404 and the app could not be installed. Here the worker is bundled by Serwist's Turbopack
// helper inside a "use cache" function, so it is prerendered with the rest of the build and
// shipped as a static file. Same source (src/app/sw.ts), same precache rules as before.
import { createSerwistRoute } from "@serwist/turbopack";
import { cacheLife } from "next/cache";

const serwist = createSerwistRoute({
  swSrc: "src/app/sw.ts",
  // esbuild-wasm works the same on Windows and on Linux build machines (no native binary).
  useNativeEsbuild: false,
  // On-device OCR files (about 17 MB) load only when someone reads a screenshot; the runtime
  // "static" rule caches them then. Never precache them on install.
  globIgnores: ["public/models/ocr/**"],
});

async function serviceWorkerSource(): Promise<string> {
  "use cache";
  // Built once per deployment. A later background refresh would run without the build files
  // (src/app/sw.ts, .next/static), fail, and keep serving this version.
  cacheLife("max");
  const res = await serwist.GET(new Request("http://localhost/sw.js"), {
    params: Promise.resolve({ path: "sw.js" }),
  });
  return res.text();
}

export async function GET(): Promise<Response> {
  return new Response(await serviceWorkerSource(), {
    headers: {
      "Content-Type": "application/javascript; charset=utf-8",
      // Registered at /sw.js with scope "/"; browsers must always check for a new version.
      "Service-Worker-Allowed": "/",
      "Cache-Control": "public, max-age=0, must-revalidate",
    },
  });
}
