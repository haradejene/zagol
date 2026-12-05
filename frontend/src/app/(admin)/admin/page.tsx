"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { AdminOrgBar } from "@/components/admin/AdminOrgBar";
import { useAdminOrg } from "@/components/admin/AdminOrgContext";
import { SeverityBadge } from "@/components/detector";
import { Badge, Card } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import { listOrgInbox, listVerificationQueue } from "@/lib/api";
import { asSeverity } from "@/lib/api/narrow";
import type { InboxEntry } from "@/types";

export default function AdminOverviewPage() {
  const { orgId } = useAdminOrg();
  const { t } = useLocale();
  const [inbox, setInbox] = useState<InboxEntry[]>([]);
  const [pendingVerifications, setPendingVerifications] = useState(0);

  useEffect(() => {
    let active = true;
    Promise.resolve()
      .then(() => listVerificationQueue())
      .then((rows) => {
        if (active) setPendingVerifications(rows.length);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!orgId.trim()) return;
    let active = true;
    Promise.resolve()
      .then(() => listOrgInbox(orgId.trim()))
      .then((rows) => {
        if (active) setInbox(rows);
      })
      .catch(() => {
        if (active) setInbox([]);
      });
    return () => {
      active = false;
    };
  }, [orgId]);

  const criticalCount = inbox.filter((c) => c.severity === "critical").length;

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
            {t("adm.overviewTitle")}
          </h1>
          <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">
            {t("adm.overviewSubtitle")}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Link
            href="/admin/registrations"
            className="inline-flex min-h-[44px] items-center rounded-xl border border-line-strong bg-cream-light px-4 text-sm font-semibold text-ink-strong"
          >
            {t("adm.verifQueueCount", { n: pendingVerifications })}
          </Link>
          <Link
            href="/admin/cases"
            className="inline-flex min-h-[44px] items-center rounded-xl bg-emerald px-4 text-sm font-bold text-white"
          >
            {t("adm.openInboxCount", { n: inbox.length })}
          </Link>
        </div>
      </div>

      <AdminOrgBar />

      <div className="grid gap-4 sm:grid-cols-3">
        <Card>
          <p className="text-xs text-ink-muted">{t("adm.sharedInbox")}</p>
          <p className="mt-1 text-2xl font-bold text-ink-strong">{inbox.length}</p>
        </Card>
        <Card>
          <p className="text-xs text-ink-muted">{t("adm.criticalTriage")}</p>
          <p className="mt-1 text-2xl font-bold text-danger">{criticalCount}</p>
        </Card>
        <Card>
          <p className="text-xs text-ink-muted">{t("adm.pendingVerifs")}</p>
          <p className="mt-1 text-2xl font-bold text-ink-strong">{pendingVerifications}</p>
        </Card>
      </div>

      <Card className="space-y-3">
        <h2 className="text-base font-semibold text-ink-strong">{t("adm.recentCases")}</h2>
        {inbox.length === 0 ? (
          <p className="text-sm text-ink-muted">
            {t("adm.selectOrgInbox")}
          </p>
        ) : (
          <ul className="space-y-2">
            {inbox.slice(0, 8).map((c) => (
              <li
                key={c.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-cream-light px-3.5 py-2.5"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-sm font-semibold text-ink-strong">
                    {c.case_code}
                  </span>
                  <SeverityBadge severity={asSeverity(c.severity ?? "medium")} />
                  <Badge tone="cream">{c.status}</Badge>
                  <Badge tone="emerald">{c.mode}</Badge>
                </div>
                <Link
                  href="/admin/cases"
                  className="text-sm font-semibold text-emerald-strong underline"
                >
                  {t("adm.openCase")}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
