"use client";

import { Phone } from "lucide-react";
import { useContent } from "@/hooks/useContent";
import { useLocale } from "@/hooks/useLocale";

export interface HelplineStripProps {
  /** "urgent" shows the danger wording (FR-CIR-5); "calm" is the everyday strip (FR-LND-7). */
  tone?: "calm" | "urgent";
  className?: string;
}

/**
 * Tap-to-call emergency strip. Numbers come only from the offline content pack
 * (Backend/data/advocate/referrals.yaml), never from inline strings (CLAUDE.md rule 8).
 * Mobile first: full-width call buttons stack on phones.
 */
export function HelplineStrip({ tone = "calm", className = "" }: HelplineStripProps) {
  const { helplines } = useContent();
  const { t } = useLocale();
  const unverified = helplines.some((h) => !h.verified);
  const urgent = tone === "urgent";

  return (
    <section
      aria-label={t("helplines.title")}
      className={`rounded-2xl border p-4 sm:p-5 ${
        urgent ? "border-pink/30 bg-pink-soft" : "border-line bg-white"
      } ${className}`}
    >
      <p className="text-base font-semibold text-ink-strong">
        {urgent ? t("helplines.urgent") : t("helplines.title")}
      </p>
      <ul className="mt-3 grid gap-2 sm:flex sm:flex-wrap">
        {helplines.map((h) => (
          <li key={h.id}>
            <a
              href={`tel:${h.tel}`}
              className="flex min-h-[48px] items-center gap-3 rounded-xl border border-emerald/25 bg-emerald-soft px-4 text-[15px] font-medium text-emerald-strong transition-colors hover:bg-emerald hover:text-white"
            >
              <Phone size={16} aria-hidden="true" className="shrink-0" />
              <span className="min-w-0 flex-1 sm:flex-none">{h.name}</span>
              <span className="font-semibold tabular-nums">{h.contact}</span>
            </a>
          </li>
        ))}
      </ul>
      {unverified && <p className="mt-3 text-sm text-ink-muted">{t("helplines.unverified")}</p>}
    </section>
  );
}
