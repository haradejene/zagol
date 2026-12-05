"use client";

import type { ElementType } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Building2,
  CreditCard,
  FolderKanban,
  LayoutDashboard,
  LogOut,
  UserCheck,
} from "lucide-react";
import { ZagolLogo } from "@/components/brand";
import { useLocale } from "@/hooks/useLocale";
import {
  ROLE_COOKIE_NAME,
  SESSION_COOKIE_NAME,
  VERIFIED_COOKIE_NAME,
} from "@/lib/auth/session";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { QuickExitButton } from "./QuickExitButton";

interface AdminNavItem {
  href: string;
  mobileLabel: string;
  label: string;
  icon: ElementType;
}

const ADMIN_NAV: AdminNavItem[] = [
  {
    href: "/admin",
    mobileLabel: "admin.nav.overview",
    label: "admin.nav.overview",
    icon: LayoutDashboard,
  },
  {
    href: "/admin/registrations",
    mobileLabel: "admin.nav.queue",
    label: "admin.nav.registrations",
    icon: UserCheck,
  },
  {
    href: "/admin/cases",
    mobileLabel: "admin.nav.cases",
    label: "admin.nav.sharedCases",
    icon: FolderKanban,
  },
  {
    href: "/admin/referrals",
    mobileLabel: "admin.nav.referrals",
    label: "admin.nav.referrals",
    icon: Building2,
  },
  {
    href: "/admin/subscription",
    mobileLabel: "admin.nav.plan",
    label: "admin.nav.subscription",
    icon: CreditCard,
  },
];

function Brand() {
  const { t } = useLocale();
  return (
    <div className="flex items-center gap-2.5">
      <ZagolLogo href="/admin" />
      <span className="rounded-full bg-emerald-soft px-2.5 py-1 text-xs font-semibold text-emerald-strong">
        {t("admin.portal")}
      </span>
    </div>
  );
}

export function AdminDashboardShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { locale, setLocale, t } = useLocale();

  const isActive = (href: string) =>
    href === "/admin" ? pathname === href : pathname.startsWith(href);

  function handleSignOut() {
    document.cookie = `${SESSION_COOKIE_NAME}=; path=/; max-age=0`;
    document.cookie = `${ROLE_COOKIE_NAME}=; path=/; max-age=0`;
    document.cookie = `${VERIFIED_COOKIE_NAME}=; path=/; max-age=0`;
    router.push("/login");
  }

  return (
    <div className="app-shell min-h-[100dvh] bg-canvas text-ink lg:flex">
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col border-r border-line bg-white lg:flex">
        <div className="flex h-16 items-center px-5">
          <Brand />
        </div>

        <nav aria-label={t("admin.navLabel")} className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
          {ADMIN_NAV.map((item) => {
            const Icon = item.icon;
            const active = isActive(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`flex min-h-[44px] items-center gap-3 rounded-xl px-3 text-[15px] transition-colors duration-150 ${
                  active
                    ? "bg-emerald-soft font-semibold text-emerald-strong"
                    : "font-medium text-ink-muted hover:bg-cream-subtle hover:text-ink-strong"
                }`}
              >
                <Icon size={18} strokeWidth={active ? 2.2 : 1.8} aria-hidden="true" />
                <span>{t(item.label)}</span>
              </Link>
            );
          })}
        </nav>

        <div className="space-y-3 border-t border-line p-4">
          <div className="flex items-center justify-between gap-2">
            <LanguageSwitcher locale={locale} onChange={setLocale} />
            <QuickExitButton label={t("dash.exit")} />
          </div>
          <div className="flex items-center justify-between gap-2 rounded-xl bg-cream-subtle px-3 py-2.5">
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-ink-strong">Advocate_12</p>
              <p className="text-xs text-ink-muted">{t("admin.partnerOrg")}</p>
            </div>
            <button
              type="button"
              onClick={handleSignOut}
              aria-label={t("dash.signOut")}
              title={t("dash.signOut")}
              className="flex h-11 w-11 shrink-0 cursor-pointer items-center justify-center rounded-lg text-ink-muted transition-colors hover:bg-white hover:text-ink-strong"
            >
              <LogOut size={18} aria-hidden="true" />
            </button>
          </div>
        </div>
      </aside>

      <header className="sticky top-0 z-30 border-b border-line bg-white/95 backdrop-blur-sm lg:hidden">
        <div className="flex h-14 items-center justify-between gap-3 px-4">
          <Brand />
          <QuickExitButton label={t("quickExit")} />
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className="min-w-0 flex-1">
        <div className="mx-auto max-w-6xl px-4 pt-5 pb-28 sm:px-6 lg:px-10 lg:py-10">{children}</div>
      </main>

      <nav
        aria-label={t("dash.mobileNav")}
        className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-white pb-[env(safe-area-inset-bottom)] lg:hidden"
      >
        <div className="grid h-16 grid-cols-5">
          {ADMIN_NAV.map((tab) => {
            const Icon = tab.icon;
            const active = isActive(tab.href);
            return (
              <Link
                key={tab.href}
                href={tab.href}
                aria-current={active ? "page" : undefined}
                className={`flex flex-col items-center justify-center gap-1 text-xs transition-colors ${
                  active ? "font-semibold text-emerald-strong" : "font-medium text-ink-muted"
                }`}
              >
                <Icon size={21} strokeWidth={active ? 2.2 : 1.8} aria-hidden="true" />
                <span>{t(tab.mobileLabel)}</span>
              </Link>
            );
          })}
        </div>
      </nav>
    </div>
  );
}
