import { Suspense } from "react";
import Link from "next/link";
import { Header } from "@/components/layout";
import { T } from "@/components/i18n";
import { HelplineStrip } from "@/components/safety/HelplineStrip";

const PUBLIC_LINKS = [
  { href: "/", label: "Home" },
  { href: "/detector", label: "Threat Check" },
  { href: "/guides", label: "Safety Guides" },
  { href: "/privacy", label: "Privacy" },
  { href: "/register", label: "Verify & Join" },
];

/** Public screens: calm canvas, one readable column on phones, helplines always in reach. */
export default function PublicLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="app-shell flex min-h-[100dvh] flex-col bg-canvas text-ink">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-lg focus:bg-emerald focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white"
      >
        <T k="common.skipToContent" />
      </a>
      <Suspense fallback={<div className="h-16 border-b border-line bg-white" />}>
        <Header links={PUBLIC_LINKS} brandHref="/" cta={{ href: "/login", label: "Login" }} />
      </Suspense>
      <main id="main-content" tabIndex={-1} className="mx-auto w-full max-w-5xl flex-1 px-4 py-6 sm:px-6 sm:py-10">{children}</main>
      <div className="mx-auto w-full max-w-5xl px-4 pb-6 sm:px-6">
        <HelplineStrip />
      </div>
      <footer className="border-t border-line bg-white">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-5 text-sm text-ink-muted sm:px-6">
          <span>Zagol</span>
          <nav aria-label="Zagol" className="flex flex-wrap gap-x-5 gap-y-2">
            <Link href="/privacy" className="hover:text-ink-strong"><T k="nav.privacy" /></Link>
            <Link href="/guides" className="hover:text-ink-strong"><T k="nav.guides" /></Link>
            <Link href="/detector" className="hover:text-ink-strong"><T k="nav.detector" /></Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
