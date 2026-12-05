import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  SUPPORTED_LOCALES,
  flattenKeys,
  interpolate,
  localeMeta,
  translate,
  type Messages,
} from "@/lib/i18n";

const load = (code: string): Messages =>
  JSON.parse(readFileSync(new URL(`../../public/locales/${code}.json`, import.meta.url), "utf8"));

describe("translate", () => {
  const en = { nav: { home: "Home" }, greet: "Hi {name}" };
  it("falls back to English, then to the key", () => {
    expect(translate({}, en, "nav.home")).toBe("Home");
    expect(translate({ nav: { home: "መነሻ" } }, en, "nav.home")).toBe("መነሻ");
    expect(translate({}, en, "missing.key")).toBe("missing.key");
  });
  it("interpolates variables", () => {
    expect(translate({}, en, "greet", { name: "Selam" })).toBe("Hi Selam");
    expect(interpolate("{a} {b}", { a: 1 })).toBe("1 {b}");
  });
});

describe("locale files (CLAUDE.md rule 8)", () => {
  const en = load("en");
  const enKeys = new Set(flattenKeys(en));

  it("ships all four languages, Tigrinya as beta", () => {
    expect(SUPPORTED_LOCALES.map((l) => l.code)).toEqual(["en", "am", "om", "ti"]);
    expect(SUPPORTED_LOCALES.find((l) => l.code === "ti")?.beta).toBe(true);
    expect(localeMeta(load("ti")).beta).toBe(true);
  });

  it.each(["am", "om", "ti"])("%s is flagged for native review until signed off", (code) => {
    expect(localeMeta(load(code)).needsNativeReview).toBe(true);
  });

  it.each(["am", "om", "ti"])("%s has no keys that English lacks", (code) => {
    const orphans = flattenKeys(load(code)).filter((k) => !enKeys.has(k));
    expect(orphans).toEqual([]);
  });

  it("English contains no helpline numbers (they come from the content pack)", () => {
    expect(JSON.stringify(en)).not.toMatch(/7711|991|550 8394/);
  });
});
