"use client";

import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Badge, Button, Card, Input } from "@/components/ui";
import { useAuth } from "@/hooks/useAuth";
import { useLocale } from "@/hooks/useLocale";
import { acceptCircleInvitation } from "@/lib/api";
import { getUnlockedVaultKeys, toB64u } from "@/lib/crypto";
import type { AcceptOut } from "@/types";

function AcceptInvitationInner() {
  const params = useSearchParams();
  const { session } = useAuth();
  const { t } = useLocale();
  const [token, setToken] = useState(() => params.get("token") ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AcceptOut | null>(null);

  async function handleAccept(e: React.FormEvent) {
    e.preventDefault();
    if (!token.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const keys = getUnlockedVaultKeys(session?.userId);
      const pk = keys ? await toB64u(keys.publicKey) : null;
      const out = await acceptCircleInvitation({
        token: token.trim(),
        public_key: pk,
      });
      setResult(out);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("circle.acceptFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="mx-auto max-w-lg space-y-4">
      <Badge tone="emerald">{t("circle.acceptBadge")}</Badge>
      <h1 className="text-2xl font-bold text-ink-strong">{t("circle.acceptTitle")}</h1>
      <p className="text-sm text-ink-muted">{t("circle.acceptHint")}</p>

      {error && (
        <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-sm text-danger">
          {error}
        </div>
      )}

      {result ? (
        <div role="status" className="space-y-2 rounded-xl border border-emerald/30 bg-emerald-soft/50 p-4 text-sm text-emerald-strong">
          <p className="font-semibold">{t("circle.acceptDone")}</p>
          <p>
            {result.linked_account ? t("circle.acceptLinked") : t("circle.acceptAlertsOnly")}
          </p>
        </div>
      ) : (
        <form onSubmit={handleAccept} className="space-y-4">
          <Input
            label={t("circle.tokenLabel")}
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder={t("circle.tokenLabel")}
            required
          />
          <Button type="submit" variant="primary" disabled={busy || !token.trim()}>
            {busy ? t("circle.accepting") : t("circle.acceptBtn")}
          </Button>
        </form>
      )}
    </Card>
  );
}

export default function AcceptCircleInvitationPage() {
  return (
    <Suspense fallback={<div className="p-6 text-sm text-ink-muted">…</div>}>
      <AcceptInvitationInner />
    </Suspense>
  );
}
