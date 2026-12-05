"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  BannerCards,
  ProtectionActivityChart,
  SourcesBreakdownDonut,
  type BannerMetric,
} from "@/components/dashboard";
import { Badge, Button, ListLink, Modal } from "@/components/ui";
import { SeverityBadge } from "@/components/detector";
import { useAuth } from "@/hooks/useAuth";
import { useLocale } from "@/hooks/useLocale";
import { deleteAccount } from "@/lib/api";
import { clearLegacyAuthCookies } from "@/lib/auth/session";
import {
  clearUnlockedVaultKeys,
  getUnlockedVaultKeys,
} from "@/lib/crypto";
import { listOwnCases } from "@/lib/vault/ownCases";
import type { CaseOut, Severity } from "@/types";

interface RecentCaseRow {
  id: string;
  code: string;
  title: string;
  source: string;
  updated: string;
  severity: Severity;
  statusLabel: string;
}

export default function DashboardPage() {
  const router = useRouter();
  const { session } = useAuth();
  const { t } = useLocale();
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [cases, setCases] = useState<CaseOut[]>([]);
  const [decryptedTitles, setDecryptedTitles] = useState<Record<string, string>>({});

  useEffect(() => {
    let active = true;
    const keys = getUnlockedVaultKeys(session?.userId);
    if (!keys) return;
    // Counts and titles come only from the vault the open PIN unlocked (FR-SAF-4).
    listOwnCases(keys)
      .then((own) => {
        if (!active) return;
        setCases(own.map((c) => c.raw));
        setDecryptedTitles(Object.fromEntries(own.map((c) => [c.raw.id, c.title])));
      })
      .catch(() => {
        // Ignore when offline or signed out
      });
    return () => {
      active = false;
    };
  }, [session?.userId]);

  const metrics: BannerMetric[] = [
    {
      label: t("dh.vaultCases"),
      value: cases.length,
      sublabel: t("dh.openCount", { n: cases.filter((c) => c.status === "open").length }),
      href: "/dashboard/evidence",
      accent: "pink",
    },
    {
      label: t("dh.encryptedItems"),
      value: cases.reduce((acc, c) => acc + c.item_count, 0),
      sublabel: t("dh.lockedPin"),
      href: "/dashboard/evidence",
      accent: "emerald",
    },
    {
      label: t("dh.sharedCases"),
      value: cases.filter((c) => c.share_mode !== "none").length,
      sublabel: t("dh.withAdvocate"),
      href: "/dashboard/evidence",
      accent: "cream",
    },
    {
      label: t("dh.accountLevel"),
      value: t("dh.tier", { n: session?.tier ?? 1 }),
      sublabel: session?.loginKinds?.join(", ") || t("dh.activeSession"),
      href: "/dashboard/settings",
      accent: "emerald",
    },
  ];

  const recentRows: RecentCaseRow[] = cases.slice(0, 4).map((c) => ({
    id: c.id,
    code: c.id.slice(0, 8),
    title: decryptedTitles[c.id] ?? t("dh.lockedCase"),
    source: t("dh.itemCount", { n: c.item_count }),
    updated: new Date(c.updated_at).toLocaleDateString(),
    severity: "medium",
    statusLabel: c.share_mode === "none" ? "private" : "shared",
  }));

  async function handleDeleteAccount() {
    setDeleting(true);
    try {
      await deleteAccount();
    } finally {
      clearUnlockedVaultKeys();
      clearLegacyAuthCookies();
      setDeleting(false);
      setDeleteOpen(false);
      router.push("/");
      router.refresh();
    }
  }

  return (
    <div className="space-y-8">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
            {t("dh.welcome", { name: session?.displayName ?? t("dash.member") })}
          </h1>
          <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">{t("dh.subtitle")}</p>
        </div>

        <div className="flex items-center gap-3">
          <Link
            href="/detector"
            className="inline-flex min-h-[44px] items-center rounded-xl border border-line-strong bg-cream-light px-4 text-sm font-semibold text-ink-strong transition-colors hover:bg-cream-subtle"
          >
            {t("dh.checkMessage")}
          </Link>
          <Link
            href="/dashboard/evidence"
            className="inline-flex min-h-[44px] items-center rounded-[14px] bg-emerald px-4 text-sm font-bold text-white transition-colors hover:bg-emerald-strong"
          >
            {t("dh.openVaultLong")}
          </Link>
        </div>
      </div>

      <BannerCards metrics={metrics} />

      <section className="rounded-2xl border border-line-strong bg-cream/45 p-5 sm:p-6">
        <div className="flex flex-col justify-between gap-4 md:flex-row md:items-center">
          <div className="space-y-1">
            <h2 className="text-lg font-bold text-ink-strong sm:text-xl">
              {cases.length > 0
                ? t("dh.addEvidence")
                : t("dh.firstCase")}
            </h2>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-3">
            <Link
              href="/dashboard/evidence"
              className="inline-flex min-h-[44px] items-center justify-center rounded-xl bg-emerald px-5 text-sm font-bold text-white transition-colors hover:bg-emerald-strong"
            >
              {t("dh.openVault")}
            </Link>
            <Link
              href="/dashboard/photo-protection"
              className="text-sm font-semibold text-ink-strong hover:underline"
            >
              {t("dh.protectPhoto")}
            </Link>
          </div>
        </div>
      </section>

      <div className="grid gap-6 lg:grid-cols-[1.35fr_0.65fr]">
        <div className="space-y-6">
          <section className="overflow-hidden rounded-2xl border border-line bg-cream-light">
            <div className="flex items-center justify-between border-b border-line/70 px-5 py-4">
              <h2 className="text-base font-semibold text-ink-strong">
                {t("dh.latestCases")}
              </h2>
              <Link
                href="/dashboard/evidence"
                className="text-xs font-semibold text-emerald hover:underline"
              >
                {t("dh.viewAll")}
              </Link>
            </div>

            {recentRows.length === 0 ? (
              <p className="px-5 py-6 text-sm text-ink-muted">
                {t("dh.noCases")}
              </p>
            ) : (
              <div className="divide-y divide-line/60">
                {recentRows.map((item) => (
                  <Link
                    key={item.id}
                    href="/dashboard/evidence"
                    className="flex items-center justify-between gap-4 px-5 py-4 transition-colors hover:bg-cream-subtle"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-ink-strong">
                        {item.title}
                      </p>
                      <p className="mt-0.5 text-xs text-ink-muted">
                        {item.code} · {item.source} · {item.updated}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <SeverityBadge severity={item.severity} />
                      <Badge
                        tone={
                          item.statusLabel === "private" ? "cream" : "emerald"
                        }
                      >
                        {t(`dh.status.${item.statusLabel}`)}
                      </Badge>
                    </div>
                  </Link>
                ))}
              </div>
            )}
          </section>

          <ProtectionActivityChart />
        </div>

        <div className="space-y-6">
          <section className="space-y-2.5">
            <h2 className="px-1 text-base font-semibold text-ink-strong">
              {t("dh.quickTools")}
            </h2>
            <ListLink
              href="/dashboard/photo-protection"
              title={t("dh.protectPhoto")}
              subtitle={t("dh.staysOnDevice")}
            />
            <ListLink
              href="/dashboard/telegram"
              title={t("dash.nav.telegram")}
              subtitle={t("dh.forwardMessages")}
            />
            <ListLink
              href="/dashboard/share-target"
              title={t("dash.nav.shareInbox")}
              subtitle={t("dh.savedFromApps")}
            />
            <ListLink
              href="/dashboard/community"
              title={t("dh.womenCommunity")}
              subtitle={t("dh.peerSupport")}
              badge={t("dh.tier", { n: 2 })}
            />
          </section>

          <SourcesBreakdownDonut />

          <div className="flex items-center justify-between px-1 pt-1 text-xs text-ink-muted">
            <Link href="/dashboard/settings" className="hover:underline">
              {t("dh.settingsLanguage")}
            </Link>
            <button
              type="button"
              onClick={() => setDeleteOpen(true)}
              className="cursor-pointer font-medium text-danger hover:underline"
            >
              {t("dh.deleteAccount")}
            </button>
          </div>
        </div>
      </div>

      <Modal
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title={t("dh.deleteTitle")}
      >
        <div className="space-y-4">
          <p className="text-sm leading-relaxed text-ink-muted">
            {t("dh.deleteBody")}
          </p>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button variant="secondary" onClick={() => setDeleteOpen(false)}>
              {t("panic.cancel")}
            </Button>
            <Button
              variant="danger"
              disabled={deleting}
              onClick={handleDeleteAccount}
            >
              {deleting ? t("dh.deleting") : t("dh.deleteConfirm")}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
