"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu, X } from "lucide-react";
import { ZagolLogo } from "@/components/brand";
import { useLocale } from "@/hooks/useLocale";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { InstallAppButton } from "./InstallAppButton";
import { QuickExitButton } from "./QuickExitButton";

export interface NavLinkItem {
  href: string;
  label: string;
}

export interface HeaderProps {
  links: NavLinkItem[];
  brandHref?: string;
  /** Main call to action on the right (Login). */
  cta?: NavLinkItem;
}

const NAV_KEY_BY_HREF: Record<string, string> = {
  "/": "nav.home",
  "/detector": "nav.detector",
  "/guides": "nav.guides",
  "/privacy": "nav.privacy",
  "/login": "nav.login",
  "/register": "nav.register",
  "/dashboard": "nav.dashboard",
  "/admin": "nav.admin",
};

/** Mobile first: logo, Quick Exit and a menu on phones; full navigation from lg. */
export function Header({ links, brandHref = "/", cta }: HeaderProps) {
  const { locale, setLocale, t } = useLocale();
  const labelFor = (item: NavLinkItem) => {
    const key = NAV_KEY_BY_HREF[item.href];
    return key ? t(key) : item.label;
  };
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const isActive = (href: string) => (href === "/" ? pathname === "/" : pathname.startsWith(href));

  return (
    <header className="sticky top-0 z-40 border-b border-line bg-white/95 backdrop-blur-sm">
      <div className="mx-auto flex h-16 max-w-5xl items-center justify-between gap-3 px-4 sm:px-6">
        <ZagolLogo href={brandHref} />

        <nav aria-label={t("common.primaryNav")} className="hidden items-center gap-1 lg:flex">
          {links.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              aria-current={isActive(link.href) ? "page" : undefined}
              className={`rounded-lg px-3 py-2 text-[15px] font-medium transition-colors ${
                isActive(link.href)
                  ? "bg-emerald-soft text-emerald-strong"
                  : "text-ink-muted hover:bg-cream-subtle hover:text-ink-strong"
              }`}
            >
              {labelFor(link)}
            </Link>
          ))}
        </nav>

        <div className="flex items-center gap-2">
          <div className="hidden sm:block">
            <LanguageSwitcher locale={locale} onChange={setLocale} />
          </div>
          {cta && (
            <Link
              href={cta.href}
              className="hidden min-h-[44px] items-center rounded-xl bg-emerald px-4 text-sm font-semibold text-white transition-colors hover:bg-emerald-strong sm:inline-flex"
            >
              {labelFor(cta)}
            </Link>
          )}
          <QuickExitButton label={t("quickExit")} />
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-label={t("common.menu")}
            aria-expanded={open}
            className="inline-flex h-11 w-11 cursor-pointer items-center justify-center rounded-xl border border-line-strong text-ink-strong lg:hidden"
          >
            {open ? <X size={20} aria-hidden="true" /> : <Menu size={20} aria-hidden="true" />}
          </button>
        </div>
      </div>

      {open && (
        <nav aria-label={t("dash.mobileNav")} className="border-t border-line bg-white px-4 pb-4 lg:hidden">
          <ul className="flex flex-col py-2">
            {[...links, ...(cta ? [cta] : [])].map((link) => (
              <li key={link.href}>
                <Link
                  href={link.href}
                  onClick={() => setOpen(false)}
                  aria-current={isActive(link.href) ? "page" : undefined}
                  className={`flex min-h-[48px] items-center rounded-xl px-3 text-base font-medium ${
                    isActive(link.href) ? "bg-emerald-soft text-emerald-strong" : "text-ink-strong hover:bg-cream-subtle"
                  }`}
                >
                  {labelFor(link)}
                </Link>
              </li>
            ))}
          </ul>
          <div className="sm:hidden">
            <LanguageSwitcher locale={locale} onChange={setLocale} />
          </div>
          <InstallAppButton className="mt-2" />
        </nav>
      )}
    </header>
  );
}
