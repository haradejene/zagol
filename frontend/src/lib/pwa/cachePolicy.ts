/**
 * Service-worker cache policy: an ALLOWLIST (frontend CLAUDE.md rule 4).
 *
 * Only the app shell, static build assets, locale files, the content pack and model artifacts
 * may be cached. Anything not listed is network-only, and `/api/*` is network-only by name so a
 * future rule can never cache a response that could contain her data.
 */

export type CacheClass =
  | "network-only" // never cached: API, signed-in pages, anything unknown
  | "build-asset" // /_next/static/* (content-hashed, immutable)
  | "static" // locales, content pack, icons, images, models, manifest
  | "public-page"; // navigations and RSC payloads of public, data-free routes

/** Public routes whose HTML contains no user data (Tier 0 screens). */
export const PUBLIC_PAGES: readonly string[] = [
  "/",
  "/detector",
  "/guides",
  "/privacy",
  "/login",
  "/register",
  "/calendar", // disguise start page (FR-SAF-2): must open offline
];

const STATIC_PREFIXES: readonly string[] = [
  "/locales/",
  "/content/",
  "/icons/",
  "/assets/",
  "/models/",
];

const STATIC_FILES: readonly string[] = ["/manifest.json", "/calendar.webmanifest", "/favicon.ico"];

export interface PolicyRequest {
  url: URL;
  method: string;
  sameOrigin: boolean;
}

export function classifyRequest({ url, method, sameOrigin }: PolicyRequest): CacheClass {
  // Writes and cross-origin requests are never cached (and the app makes no cross-origin calls).
  if (method.toUpperCase() !== "GET" || !sameOrigin) return "network-only";
  const path = url.pathname;
  if (path === "/api" || path.startsWith("/api/")) return "network-only";
  if (path === "/sw.js") return "network-only";
  if (path.startsWith("/_next/static/")) return "build-asset";
  if (STATIC_FILES.includes(path) || STATIC_PREFIXES.some((p) => path.startsWith(p))) {
    return "static";
  }
  const page = path.length > 1 ? path.replace(/\/+$/, "") : path;
  if (PUBLIC_PAGES.includes(page)) return "public-page";
  return "network-only";
}
