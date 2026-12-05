"use client";

import { useEffect, useState } from "react";
import { AdminOrgBar } from "@/components/admin/AdminOrgBar";
import { useAdminOrg } from "@/components/admin/AdminOrgContext";
import { Badge, Card } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import { listOrgReferrals } from "@/lib/api";
import type { ReferralServiceOut } from "@/types";

export default function AdminReferralsPage() {
  const { orgId } = useAdminOrg();
  const { t } = useLocale();
  const [services, setServices] = useState<ReferralServiceOut[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!orgId.trim()) return;
    let active = true;
    Promise.resolve()
      .then(() => listOrgReferrals(orgId.trim()))
      .then((rows) => {
        if (active) {
          setServices(rows);
          setError(null);
        }
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : t("adm.referralsFailed"));
      });
    return () => {
      active = false;
    };
  }, [orgId, t]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("adm.referralsTitle")}
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">
          {t("adm.referralsSubtitle")}
        </p>
      </div>

      <AdminOrgBar />

      {error && (
        <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft px-4 py-3 text-sm text-danger">
          {error}
        </div>
      )}

      {services.length === 0 ? (
        <Card>
          <p className="text-sm text-ink-muted">
            {t("adm.selectOrgReferrals")}
          </p>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {services.map((s) => (
            <Card key={s.id} className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-bold text-ink-strong">{s.name}</h2>
                <Badge tone="emerald">{s.kind}</Badge>
              </div>
              <p className="text-sm text-ink-muted">{s.contact}</p>
              {s.note && <p className="text-xs text-ink-muted">{s.note}</p>}
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
