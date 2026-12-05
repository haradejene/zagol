import { describe, expect, it } from "vitest";
import { PUBLIC_PAGES, classifyRequest } from "@/lib/pwa/cachePolicy";

const origin = "https://zagol.example";
const get = (path: string, sameOrigin = true) =>
  classifyRequest({ url: new URL(path, origin), method: "GET", sameOrigin });

describe("service worker cache policy (CLAUDE.md rule 4: allowlist)", () => {
  it.each([
    "/api/v1/me",
    "/api/v1/me/keybag",
    "/api/v1/cases",
    "/api/v1/cases/0190/items",
    "/api/v1/items/0190/blob",
    "/api/v1/cases/0190/chain",
    "/api/v1/verify/ABCD",
    "/api",
  ])("never caches API responses: %s", (path) => {
    expect(get(path)).toBe("network-only");
  });

  it.each([
    "/dashboard",
    "/dashboard/evidence",
    "/dashboard/share-target",
    "/admin",
    "/admin/cases",
    "/some/unknown/route",
  ])("signed-in and unknown routes are network-only: %s", (path) => {
    expect(get(path)).toBe("network-only");
  });

  it("never caches writes or cross-origin requests", () => {
    for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
      expect(classifyRequest({ url: new URL("/detector", origin), method, sameOrigin: true })).toBe(
        "network-only",
      );
    }
    expect(get("https://cdn.example/lib.js", false)).toBe("network-only");
  });

  it("caches only static, data-free resources", () => {
    expect(get("/_next/static/chunks/app.js")).toBe("build-asset");
    expect(get("/locales/am.json")).toBe("static");
    expect(get("/content/helplines.json")).toBe("static");
    expect(get("/icons/icon-192.svg")).toBe("static");
    expect(get("/manifest.json")).toBe("static");
    expect(get("/calendar.webmanifest")).toBe("static");
    expect(get("/calendar")).toBe("public-page");
    expect(get("/sw.js")).toBe("network-only");
  });

  it("public pages are the Tier 0 screens only", () => {
    for (const page of PUBLIC_PAGES) expect(get(page)).toBe("public-page");
    expect(get("/detector/")).toBe("public-page");
    expect(PUBLIC_PAGES.some((p) => p.startsWith("/dashboard") || p.startsWith("/admin"))).toBe(
      false,
    );
  });
});
