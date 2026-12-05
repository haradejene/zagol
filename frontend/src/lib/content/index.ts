/**
 * Offline content pack (built by `npm run sync:content` from Backend/data; see scripts/).
 * Helplines, guidance templates and KB articles come only from here, never from inline strings
 * (CLAUDE.md rule 8). Files are static, same-origin and safe for the service worker to cache.
 */
import type { Locale } from "@/types";

export interface HelplineEntry {
  id: string;
  name: string;
  kind: "helpline" | "police" | "legal_aid";
  contact: string;
  tel: string;
  languages: string[];
  /** False until partners confirm the number; the UI shows "verify before launch". */
  verified: boolean;
  source: string | null;
}

export interface TemplateEntry {
  text: string;
  needsNativeReview: boolean;
  audioId?: string;
}

export type TemplateNamespace = Record<string, TemplateEntry>;
export type TemplatePack = Record<string, TemplateNamespace>;

export interface KbArticle {
  id: string;
  title: string;
  language: string;
  source: string | null;
  lastUpdated: string | null;
  audience: string | null;
  verifiedBy: string | null;
  needsNativeReview: boolean;
  body: string;
}

const cache = new Map<string, Promise<unknown>>();

function loadJson<T>(name: string): Promise<T> {
  let pending = cache.get(name);
  if (!pending) {
    pending = fetch(`/content/${name}`).then((res) => {
      if (!res.ok) throw new Error(`content_unavailable:${name}`);
      return res.json();
    });
    pending.catch(() => cache.delete(name));
    cache.set(name, pending);
  }
  return pending as Promise<T>;
}

export function loadHelplines(): Promise<HelplineEntry[]> {
  return loadJson<HelplineEntry[]>("helplines.json");
}

export function loadTemplates(locale: Locale): Promise<TemplatePack> {
  return loadJson<TemplatePack>(`templates.${locale}.json`);
}

export function loadKb(): Promise<KbArticle[]> {
  return loadJson<KbArticle[]>("kb.json");
}

/** Template text for her language, falling back to English (the backend does the same). */
export function templateText(
  primary: TemplatePack,
  english: TemplatePack,
  namespace: string,
  key: string,
): TemplateEntry | undefined {
  return primary[namespace]?.[key] ?? english[namespace]?.[key];
}
