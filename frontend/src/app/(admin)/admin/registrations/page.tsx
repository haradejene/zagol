"use client";

import { useCallback, useEffect, useState } from "react";
import { AdminOrgBar } from "@/components/admin/AdminOrgBar";
import { Badge, Button, Card } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import {
  decideVerification,
  listVerificationQueue,
  revokeUserVerification,
  type VerificationQueueItem,
} from "@/lib/api";

export default function AdminRegistrationsPage() {
  const { t } = useLocale();
  const [queue, setQueue] = useState<VerificationQueueItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const rows = await listVerificationQueue();
      setQueue(rows);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.queueFailed"));
    }
  }, [t]);

  useEffect(() => {
    let active = true;
    Promise.resolve().then(() => {
      if (active) void load();
    });
    return () => {
      active = false;
    };
  }, [load]);

  async function handleDecision(id: string, decision: "approved" | "rejected") {
    setBusy(true);
    setError(null);
    try {
      await decideVerification(id, decision);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.decisionFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleRevoke(userId: string) {
    setBusy(true);
    setError(null);
    try {
      await revokeUserVerification(userId);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.revokeFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("adm.queueTitle")}
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">
          {t("adm.queueSubtitle")}
        </p>
      </div>

      <AdminOrgBar />

      {error && (
        <div role="alert" className="rounded-xl bg-danger-soft px-4 py-3 text-sm text-danger">
          {error}
        </div>
      )}

      {queue.length === 0 ? (
        <Card>
          <p className="text-sm text-ink-muted">{t("adm.queueEmpty")}</p>
        </Card>
      ) : (
        <div className="space-y-3">
          {queue.map((item) => (
            <Card key={item.id} className="flex flex-wrap items-center justify-between gap-3">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <span className="font-mono text-sm font-semibold text-ink-strong">
                    {item.id.slice(0, 8)}
                  </span>
                  <Badge tone={item.status === "approved" ? "emerald" : "cream"}>
                    {item.status}
                  </Badge>
                </div>
                <p className="text-xs text-ink-muted">
                  {t("adm.userSubmitted", { user: item.user_id.slice(0, 8), when: new Date(item.submitted_at).toLocaleString() })}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="primary"
                  size="sm"
                  disabled={busy}
                  onClick={() => void handleDecision(item.id, "approved")}
                >
                  {t("adm.approve")}
                </Button>
                <Button
                  type="button"
                  variant="danger"
                  size="sm"
                  disabled={busy}
                  onClick={() => void handleDecision(item.id, "rejected")}
                >
                  {t("adm.reject")}
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={busy}
                  onClick={() => void handleRevoke(item.user_id)}
                >
                  {t("adm.revokeTier2")}
                </Button>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
