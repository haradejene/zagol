"use client";

import { useState } from "react";
import { Badge, Button, Card, Input } from "@/components/ui";
import { enrollAdminMfa, verifyAdminMfa } from "@/lib/api";
import { useAdminOrg } from "./AdminOrgContext";
import { useLocale } from "@/hooks/useLocale";

export function AdminOrgBar() {
  const {
    orgId,
    setOrgId,
    availableOrgs,
    mfaVerified,
    setMfaVerified,
    memberKeys,
    generateAndRegisterKey,
  } = useAdminOrg();
  const { t } = useLocale();
  const [totpCode, setTotpCode] = useState("");
  const [enrollUri, setEnrollUri] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleEnroll() {
    setBusy(true);
    setError(null);
    try {
      const res = await enrollAdminMfa();
      setEnrollUri(`${res.secret} (${res.otpauth_uri})`);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.mfaEnrollFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleVerify(e: React.FormEvent) {
    e.preventDefault();
    if (!totpCode.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await verifyAdminMfa({ code: totpCode.trim() });
      setMfaVerified(res.verified);
      setTotpCode("");
      setNote(t("adm.mfaVerifiedNote"));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.totpInvalid"));
    } finally {
      setBusy(false);
    }
  }

  async function handleRegisterKey() {
    setBusy(true);
    setError(null);
    try {
      await generateAndRegisterKey();
      setNote(t("adm.keyRegistered"));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.keyFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="space-y-3 border-line bg-cream-light">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-semibold text-ink-strong">{t("adm.orgMfa")}</span>
          <Badge tone={mfaVerified ? "emerald" : "cream"}>
            {mfaVerified ? t("adm.mfaVerified") : t("adm.mfaRequired")}
          </Badge>
          <Badge tone={memberKeys ? "emerald" : "cream"}>
            {memberKeys ? t("adm.keyReady") : t("adm.noKey")}
          </Badge>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={() => void handleEnroll()}>
            {t("adm.enrollMfa")}
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={busy || !orgId.trim()}
            onClick={() => void handleRegisterKey()}
          >
            {t("adm.registerKey")}
          </Button>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        {availableOrgs.length > 0 ? (
          <label className="block space-y-1 text-xs font-semibold text-ink-strong">
            <span>{t("adm.organisation")}</span>
            <select
              value={orgId}
              onChange={(e) => setOrgId(e.target.value)}
              className="h-11 w-full rounded-xl border border-line-strong bg-white px-3 text-sm"
            >
              {availableOrgs.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name} ({o.status})
                </option>
              ))}
            </select>
          </label>
        ) : (
          <Input
            label={t("adm.orgIdLabel")}
            value={orgId}
            onChange={(e) => setOrgId(e.target.value)}
            placeholder={t("adm.orgIdPlaceholder")}
          />
        )}

        <form onSubmit={handleVerify} className="flex items-end gap-2">
          <div className="flex-1">
            <Input
              label={t("adm.totpLabel")}
              value={totpCode}
              onChange={(e) => setTotpCode(e.target.value)}
              placeholder="123456"
            />
          </div>
          <Button type="submit" variant="primary" size="sm" disabled={busy || !totpCode.trim()}>
            {t("adm.verifyMfa")}
          </Button>
        </form>
      </div>

      {enrollUri && (
        <p className="rounded-lg bg-white p-2 font-mono text-xs break-all text-ink-strong">
          {t("adm.mfaSecret")} {enrollUri}
        </p>
      )}
      {note && <p className="text-xs font-medium text-emerald-strong">{note}</p>}
      {error && <p className="text-xs font-medium text-danger">{error}</p>}
    </Card>
  );
}
