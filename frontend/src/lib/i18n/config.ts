import type { Locale } from "@/types";
import type { Messages } from "./translate";

export const SUPPORTED_LOCALES: {
  code: Locale;
  label: string;
  nativeLabel: string;
  beta?: boolean;
}[] = [
  { code: "en", label: "English", nativeLabel: "English" },
  { code: "am", label: "Amharic", nativeLabel: "አማርኛ" },
  { code: "om", label: "Afaan Oromoo", nativeLabel: "Afaan Oromoo" },
  // FR-LND-4: Tigrinya is offered as a labelled beta.
  { code: "ti", label: "Tigrinya (beta)", nativeLabel: "ትግርኛ (beta)", beta: true },
];

export const DEFAULT_LOCALE: Locale = "en";
export const LOCALE_STORAGE_KEY = "zagol_locale";

export function isSupportedLocale(value: string): value is Locale {
  return SUPPORTED_LOCALES.some((l) => l.code === value);
}

const cache = new Map<Locale, Promise<Messages>>();

/** Locale files are static and same-origin; cached in memory and by the service worker. */
export function loadLocaleMessages(locale: Locale): Promise<Messages> {
  let pending = cache.get(locale);
  if (!pending) {
    pending = fetch(`/locales/${locale}.json`).then((response) => {
      if (!response.ok) throw new Error(`Unable to load translations for ${locale}`);
      return response.json() as Promise<Messages>;
    });
    pending.catch(() => cache.delete(locale));
    cache.set(locale, pending);
  }
  return pending;
}
