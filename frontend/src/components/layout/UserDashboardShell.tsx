"use client";

import { useState, type ElementType } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  FolderLock,
  Home,
  Image as ImageIcon,
  LogOut,
  Menu,
  MessageSquare,
  Send,
  Settings,
  Share2,
  ShieldAlert,
  Sparkles,
  Users,
  X,
} from "lucide-react";
import { ZagolLogo } from "@/components/brand";
import { VaultLockGate } from "@/components/safety/VaultLockGate";
import { useAuth } from "@/hooks/useAuth";
import { useLocale } from "@/hooks/useLocale";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { QuickExitButton } from "./QuickExitButton";

interface NavItem {
  href: string;
  /** Locale key. */
  label: string;
  icon: ElementType;
}

const PRIMARY_NAV: NavItem[] = [
  { href: "/dashboard", label: "dash.nav.home", icon: Home },
  { href: "/dashboard/evidence", label: "dash.nav.evidence", icon: FolderLock },
  { href: "/dashboard/photo-protection", label: "dash.nav.photos", icon: ImageIcon },
  { href: "/dashboard/assistant", label: "dash.nav.assistant", icon: Sparkles },
  { href: "/dashboard/community", label: "dash.nav.community", icon: Users },
];

const SECONDARY_NAV: NavItem[] = [
  { href: "/dashboard/circle", label: "dash.nav.circle", icon: ShieldAlert },
  { href: "/dashboard/stalking", label: "dash.nav.stalking", icon: ShieldAlert },
  { href: "/dashboard/verification", label: "dash.nav.verification", icon: Users },
  { href: "/dashboard/telegram", label: "dash.nav.telegram", icon: Send },
  { href: "/dashboard/share-target", label: "dash.nav.shareInbox", icon: Share2 },
  { href: "/dashboard/settings", label: "dash.nav.settings", icon: Settings },
];

// Phones: the four most used screens as tabs, the rest under "More".
const MOBILE_TABS: NavItem[] = [
  { href: "/dashboard", label: "dash.nav.home", icon: Home },
  { href: "/dashboard/evidence", label: "dash.nav.vault", icon: FolderLock },
  { href: "/dashboard/assistant", label: "dash.nav.assistantShort", icon: MessageSquare },
  { href: "/dashboard/photo-protection", label: "dash.nav.photosShort", icon: ImageIcon },
];

const MORE_ITEMS: NavItem[] = [
  { href: "/dashboard/circle", label: "dash.nav.circle", icon: ShieldAlert },
  { href: "/dashboard/stalking", label: "dash.nav.stalking", icon: ShieldAlert },
  { href: "/dashboard/verification", label: "dash.nav.verification", icon: Users },
  { href: "/dashboard/telegram", label: "dash.nav.telegram", icon: Send },
  { href: "/dashboard/share-target", label: "dash.nav.shareInbox", icon: Share2 },
  { href: "/dashboard/community", label: "dash.nav.community", icon: Users },
  { href: "/dashboard/settings", label: "dash.nav.settingsPrivacy", icon: Settings },
];

function SideLink({ item, active }: { item: NavItem; active: boolean }) {
  const { t } = useLocale();
  const Icon = item.icon;
  return (
    <Link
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
}

export function UserDashboardShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { locale, setLocale, t } = useLocale();
  const { session, signOut } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);

  const isActive = (href: string) =>
    href === "/dashboard" ? pathname === href : pathname.startsWith(href);

  async function handleSignOut() {
    await signOut();
    router.push("/login");
    router.refresh();
  }

  const displayName = session?.displayName ?? t("dash.member");
  const tierLabel =
    session && session.tier >= 2 ? t("dash.tier2Member") : t("dash.tier1Member");
  const moreActive = MORE_ITEMS.some((item) => isActive(item.href));

  return (
    <div className="app-shell min-h-[100dvh] bg-canvas text-ink lg:flex">
      {/* Desktop sidebar */}
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col border-r border-line bg-white lg:flex">
        <div className="flex h-16 items-center px-5">
          <ZagolLogo href="/dashboard" />
        </div>

        <nav aria-label={t("dash.navLabel")} className="flex-1 space-y-6 overflow-y-auto px-3 py-4">
          <div className="space-y-1">
            {PRIMARY_NAV.map((item) => (
              <SideLink key={item.href} item={item} active={isActive(item.href)} />
            ))}
          </div>
          <div className="space-y-1 border-t border-line pt-4">
            <p className="px-3 pb-1 text-xs font-semibold tracking-wide text-ink-faint uppercase">{t("dash.tools")}</p>
            {SECONDARY_NAV.map((item) => (
              <SideLink key={item.href} item={item} active={isActive(item.href)} />
            ))}
          </div>
        </nav>

        <div className="space-y-3 border-t border-line p-4">
          <div className="flex items-center justify-between gap-2">
            <LanguageSwitcher locale={locale} onChange={setLocale} />
            <QuickExitButton label={t("dash.exit")} />
          </div>
          <div className="flex items-center justify-between gap-2 rounded-xl bg-cream-subtle px-3 py-2.5">
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-ink-strong">{displayName}</p>
              <p className="text-xs text-ink-muted">{tierLabel}</p>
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

      {/* Phone top bar: Quick Exit always one tap away */}
      <header className="sticky top-0 z-30 border-b border-line bg-white/95 backdrop-blur-sm lg:hidden">
        <div className="flex h-14 items-center justify-between gap-3 px-4">
          <ZagolLogo href="/dashboard" />
          <QuickExitButton label={t("quickExit")} />
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className="min-w-0 flex-1">
        <div className="mx-auto max-w-5xl px-4 pt-5 pb-28 sm:px-6 lg:px-10 lg:py-10">
          <VaultLockGate>{children}</VaultLockGate>
        </div>
      </main>

      {/* Phone bottom tabs */}
      <nav
        aria-label={t("dash.mobileNav")}
        className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-white pb-[env(safe-area-inset-bottom)] lg:hidden"
      >
        <div className="grid h-16 grid-cols-5">
          {MOBILE_TABS.map((tab) => {
            const Icon = tab.icon;
            const active = isActive(tab.href);
            return (
              <Link
                key={tab.href}
                href={tab.href}
                onClick={() => setMenuOpen(false)}
                aria-current={active ? "page" : undefined}
                className={`flex flex-col items-center justify-center gap-1 text-xs transition-colors ${
                  active ? "font-semibold text-emerald-strong" : "font-medium text-ink-muted"
                }`}
              >
                <Icon size={21} strokeWidth={active ? 2.2 : 1.8} aria-hidden="true" />
                <span>{t(tab.label)}</span>
              </Link>
            );
          })}
          <button
            type="button"
            onClick={() => setMenuOpen((prev) => !prev)}
            aria-expanded={menuOpen}
            aria-label={t("dash.moreTools")}
            className={`flex cursor-pointer flex-col items-center justify-center gap-1 text-xs transition-colors ${
              menuOpen || moreActive ? "font-semibold text-emerald-strong" : "font-medium text-ink-muted"
            }`}
          >
            {menuOpen ? <X size={21} aria-hidden="true" /> : <Menu size={21} aria-hidden="true" />}
            <span>{t("dash.more")}</span>
          </button>
        </div>
      </nav>

      {/* Phone "More" sheet */}
      {menuOpen && (
        <div className="fixed inset-0 z-20 bg-ink-strong/30 lg:hidden" onClick={() => setMenuOpen(false)}>
          <div
            className="fixed inset-x-0 bottom-16 rounded-t-3xl bg-white p-4 pb-5 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="space-y-1">
              {MORE_ITEMS.map((item) => {
                const Icon = item.icon;
                const active = isActive(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setMenuOpen(false)}
                    className={`flex min-h-[52px] items-center gap-3 rounded-xl px-3 text-base ${
                      active ? "bg-emerald-soft font-semibold text-emerald-strong" : "font-medium text-ink-strong hover:bg-cream-subtle"
                    }`}
                  >
                    <Icon size={20} aria-hidden="true" />
                    <span>{t(item.label)}</span>
                  </Link>
                );
              })}
            </div>
            <div className="mt-3 flex items-center justify-between gap-3 border-t border-line pt-3">
              <LanguageSwitcher locale={locale} onChange={setLocale} />
              <button
                type="button"
                onClick={handleSignOut}
                className="flex min-h-[48px] cursor-pointer items-center gap-2 rounded-xl px-3 text-base font-medium text-danger hover:bg-danger-soft"
              >
                <LogOut size={18} aria-hidden="true" />
                <span>{t("dash.signOut")}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
