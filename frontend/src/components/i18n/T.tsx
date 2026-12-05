"use client";

import { useLocale } from "@/hooks/useLocale";
import type { TranslateVars } from "@/lib/i18n";

/** Translated text for server components, which cannot call the `useLocale` hook themselves. */
export function T({ k, vars }: { k: string; vars?: TranslateVars }) {
  const { t } = useLocale();
  return <>{t(k, vars)}</>;
}
