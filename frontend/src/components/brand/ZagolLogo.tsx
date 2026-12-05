"use client";

import Link from "next/link";
import { useLocale } from "@/hooks/useLocale";

/** Same shell emblem the home page uses (self-hosted asset, no third-party request). */
export const SHELL_LOGO_SRC =
  "/assets/aistudio/47525ec03a3c4724e625faea0da6685dafe5cfa4__4__69e89b86.png";

export interface ZagolLogoProps {
  href?: string;
  /** "ink" on light surfaces (default), "cream" on dark or pink ones. */
  tone?: "cream" | "ink";
  className?: string;
}

/** "ZAG◯L" wordmark: the O is the protective shell, as on the home page. */
export function ZagolLogo({ href = "/", tone = "ink", className = "" }: ZagolLogoProps) {
  const { t } = useLocale();
  const color = tone === "cream" ? "text-cream" : "text-ink-strong";
  return (
    <Link
      href={href}
      aria-label={t("common.home")}
      className={`inline-flex h-11 shrink-0 items-center gap-[1px] text-[21px] font-extrabold leading-none tracking-[0.04em] select-none ${color} ${className}`}
    >
      <span aria-hidden="true">ZAG</span>
      <span aria-hidden="true" className="inline-flex h-[21px] w-[21px] items-center justify-center">
        {/* Self-hosted static emblem; next/image adds nothing for a 24px logo. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={SHELL_LOGO_SRC}
          alt=""
          className="h-full w-full object-contain drop-shadow-[0_1px_2px_rgba(0,0,0,0.12)]"
        />
      </span>
      <span aria-hidden="true">L</span>
    </Link>
  );
}
