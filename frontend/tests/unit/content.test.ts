import { execFileSync } from "node:child_process";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import type { HelplineEntry } from "@/lib/content";

const root = fileURLToPath(new URL("../..", import.meta.url));
const helplines: HelplineEntry[] = JSON.parse(
  readFileSync(join(root, "public/content/helplines.json"), "utf8"),
);

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [path];
  });
}

/**
 * Files still allowed to mention a helpline number, each with a reason. Shrink this list;
 * never grow it without a reason (CLAUDE.md rule 8).
 */
const ALLOWED_INLINE_NUMBERS = new Map<string, string>([
  // Home page design is frozen by the product owner; its footer keeps the "Emergency 991" link.
  ["src/components/home/HomeLanding.tsx", "home page frozen"],
  // Generated OpenAPI types (descriptions may quote numbers).
  ["src/lib/api/schema.d.ts", "generated"],
]);

describe("content pack", () => {
  it("is in sync with Backend/data (run `npm run sync:content`)", () => {
    expect(() =>
      execFileSync(process.execPath, ["scripts/sync-content.mjs", "--check"], { cwd: root }),
    ).not.toThrow();
  }, 15_000);

  it("lists only the approved contacts, all marked unverified until partners confirm", () => {
    expect(helplines.map((h) => h.contact).sort()).toEqual(["+251 11 550 8394", "7711", "991"]);
    for (const h of helplines) {
      expect(h.tel).toMatch(/^\+?\d+$/);
      expect(h.verified).toBe(false);
    }
  });

  it("no helpline number is hard-coded in the UI", () => {
    const offenders = walk(join(root, "src"))
      .filter((f) => /\.(tsx?|json)$/.test(f))
      .map((f) => relative(root, f).replace(/\\/g, "/"))
      .filter((f) => !ALLOWED_INLINE_NUMBERS.has(f))
      .filter((f) => /\b7711\b|\b991\b|550 8394/.test(readFileSync(join(root, f), "utf8")));
    expect(offenders).toEqual([]);
  });
});
