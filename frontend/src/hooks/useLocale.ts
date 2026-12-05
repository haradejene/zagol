"use client";

import {
  useCallback,
  useEffect,
  useState,
  useSyncExternalStore,
} from "react";
import type { Locale } from "@/types";
import {
  DEFAULT_LOCALE,
  LOCALE_STORAGE_KEY,
  isSupportedLocale,
  loadLocaleMessages,
  localeMeta,
  translate,
  type Messages,
  type TranslateVars,
} from "@/lib/i18n";
// English ships inside the bundle: it is the fallback, so text never flashes as raw keys while
// another language file loads.
import EN_MESSAGES from "../../public/locales/en.json";

const LOCALE_EVENT = "zagol:locale-change";

function subscribeLocale(onStoreChange: () => void): () => void {
  window.addEventListener("storage", onStoreChange);
  window.addEventListener(LOCALE_EVENT, onStoreChange);
  return () => {
    window.removeEventListener("storage", onStoreChange);
    window.removeEventListener(LOCALE_EVENT, onStoreChange);
  };
}

function getLocaleSnapshot(): Locale {
  // The language choice is the only thing kept in localStorage (FR-LND-4: remembered on device).
  const stored = window.localStorage.getItem(LOCALE_STORAGE_KEY);
  return stored && isSupportedLocale(stored) ? stored : DEFAULT_LOCALE;
}

function getServerLocaleSnapshot(): Locale {
  return DEFAULT_LOCALE;
}

export function useLocale() {
  const locale = useSyncExternalStore(
    subscribeLocale,
    getLocaleSnapshot,
    getServerLocaleSnapshot,
  );
  const [loaded, setLoaded] = useState<{ locale: Locale; messages: Messages } | null>(null);
  const fallback = EN_MESSAGES as Messages;
  const messages: Messages =
    locale === DEFAULT_LOCALE ? fallback : loaded?.locale === locale ? loaded.messages : fallback;

  // Screen readers pick their voice from <html lang>; keep it in step with the chosen language.
  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  useEffect(() => {
    if (locale === DEFAULT_LOCALE) return;
    let active = true;
    loadLocaleMessages(locale)
      .catch(() => ({}))
      .then((primary) => {
        if (active) setLoaded({ locale, messages: primary });
      });
    return () => {
      active = false;
    };
  }, [locale]);

  const setLocale = useCallback((next: Locale) => {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(LOCALE_STORAGE_KEY, next);
      window.dispatchEvent(new Event(LOCALE_EVENT));
    }
  }, []);

  /** `t("nav.home")`; falls back to English, then to the key, while files load. */
  const t = useCallback(
    (key: string, vars?: TranslateVars) => translate(messages, fallback, key, vars),
    [messages, fallback],
  );

  return {
    locale,
    setLocale,
    messages,
    t,
    needsNativeReview: locale !== "en" && localeMeta(messages).needsNativeReview,
  };
}
