"use client";

import { useLocale } from "@/hooks/useLocale";
import { SUPPORTED_LOCALES } from "@/lib/i18n";
import type { Locale } from "@/types";

export interface LanguageSwitcherProps {
  locale: Locale;
  onChange: (next: Locale) => void;
}

export function LanguageSwitcher({ locale, onChange }: LanguageSwitcherProps) {
  const { t } = useLocale();
  return (
    <select
      aria-label={t("common.selectLanguage")}
      value={locale}
      onChange={(e) => onChange(e.target.value as Locale)}
      className="min-h-[44px] max-w-[8.5rem] rounded-xl border border-line-strong bg-white px-3 text-sm font-medium text-ink-strong focus:border-emerald focus:outline-none"
    >
      {SUPPORTED_LOCALES.map((item) => (
        <option key={item.code} value={item.code}>
          {item.nativeLabel}
        </option>
      ))}
    </select>
  );
}
