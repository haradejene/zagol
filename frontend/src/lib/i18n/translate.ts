/**
 * Pure i18n helpers (no React, no fetch) so they are unit-testable.
 *
 * Locale files live in `public/locales/<locale>.json`. Each file may carry
 * `_meta: { needsNativeReview: boolean }`. Machine-written `am`/`om`/`ti` text keeps
 * `needsNativeReview: true` until a native speaker signs off (CLAUDE.md rule 8). Missing keys
 * fall back to English: an honest English string beats an invented local-language one.
 */

export type Messages = Record<string, unknown>;
export type TranslateVars = Record<string, string | number>;

export interface LocaleMeta {
  needsNativeReview: boolean;
  beta?: boolean;
}

export function lookup(messages: Messages, key: string): string | undefined {
  let node: unknown = messages;
  for (const part of key.split(".")) {
    if (!node || typeof node !== "object") return undefined;
    node = (node as Record<string, unknown>)[part];
  }
  return typeof node === "string" ? node : undefined;
}

export function interpolate(template: string, vars?: TranslateVars): string {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) =>
    name in vars ? String(vars[name]) : match,
  );
}

/** Primary locale, then English, then the key itself (visible in review, never blank). */
export function translate(
  primary: Messages,
  fallback: Messages,
  key: string,
  vars?: TranslateVars,
): string {
  const text = lookup(primary, key) ?? lookup(fallback, key) ?? key;
  return interpolate(text, vars);
}

export function localeMeta(messages: Messages): LocaleMeta {
  const meta = messages._meta;
  if (meta && typeof meta === "object") {
    const m = meta as Record<string, unknown>;
    return { needsNativeReview: m.needsNativeReview !== false, beta: m.beta === true };
  }
  return { needsNativeReview: true };
}

/** All dot-paths to string leaves, excluding `_meta`. Used by the locale parity test. */
export function flattenKeys(messages: Messages, prefix = ""): string[] {
  const keys: string[] = [];
  for (const [k, v] of Object.entries(messages)) {
    if (!prefix && k === "_meta") continue;
    const path = prefix ? `${prefix}.${k}` : k;
    if (typeof v === "string") keys.push(path);
    else if (v && typeof v === "object") keys.push(...flattenKeys(v as Messages, path));
  }
  return keys;
}
