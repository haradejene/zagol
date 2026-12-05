"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Input } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import {
  getVerificationConsentInfo,
  getVerificationStatus,
  redeemVerificationQr,
  requestVouch,
  startIdChallenge,
  submitIdVerification,
  submitVouch,
  type IdChallenge,
  type VerificationStatusOut,
} from "@/lib/api";

export default function Tier2VerificationPage() {
  const { t } = useLocale();
  const [status, setStatus] = useState<VerificationStatusOut | null>(null);
  const [consentText, setConsentText] = useState<string | null>(null);
  const [qrToken, setQrToken] = useState("");
  const [vouchCode, setVouchCode] = useState("");
  const [myVouchCode, setMyVouchCode] = useState<string | null>(null);
  const [challenge, setChallenge] = useState<IdChallenge | null>(null);
  const [idFile, setIdFile] = useState<File | null>(null);
  const [selfieFile, setSelfieFile] = useState<File | null>(null);
  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [st, info] = await Promise.all([
        getVerificationStatus(),
        getVerificationConsentInfo().catch(() => null),
      ]);
      setStatus(st);
      if (info) setConsentText(info.text);
    } catch {
      // Unauthenticated or offline
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.resolve().then(() => {
      if (active) void load();
    });
    return () => {
      active = false;
    };
  }, [load]);

  async function handleRedeemQr(e: React.FormEvent) {
    e.preventDefault();
    if (!qrToken.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await redeemVerificationQr(qrToken.trim());
      setQrToken("");
      setBanner(t("verif.qrRedeemed"));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("verif.qrFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleRequestVouch() {
    setBusy(true);
    setError(null);
    try {
      const res = await requestVouch();
      setMyVouchCode(res.code);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("verif.vouchCodeFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmitVouch(e: React.FormEvent) {
    e.preventDefault();
    if (!vouchCode.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await submitVouch(vouchCode.trim());
      setVouchCode("");
      setBanner(t("verif.vouchRecorded"));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("verif.vouchFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleStartId() {
    setBusy(true);
    setError(null);
    try {
      const ch = await startIdChallenge();
      setChallenge(ch);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("verif.challengeFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmitId(e: React.FormEvent) {
    e.preventDefault();
    if (!challenge || !idFile || !selfieFile) return;
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("verification_id", challenge.challenge_id);
      form.append("consent", "true");
      form.append("liveness_action_performed", challenge.liveness_action);
      // Files picked from the device, not a live camera capture.
      form.append("capture_source", "gallery");
      form.append("id_image", idFile);
      form.append("selfie_image", selfieFile);
      await submitIdVerification(form);
      setChallenge(null);
      setIdFile(null);
      setSelfieFile(null);
      setBanner(t("verif.idSubmitted"));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("verif.idFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
            {t("verif.title")}
          </h1>
          <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">
            {t("verif.subtitle")}
          </p>
        </div>
        {status && (
          <Badge tone={status.tier >= 2 ? "emerald" : "cream"}>
            {t("dh.tier", { n: status.tier })} · {status.status}
          </Badge>
        )}
      </div>

      {consentText && (
        <Card className="bg-cream-light text-sm text-ink-strong">{consentText}</Card>
      )}
      {banner && <div role="status" className="rounded-xl bg-emerald-soft px-4 py-3 text-sm text-emerald-strong">{banner}</div>}
      {error && <div role="alert" className="rounded-xl bg-danger-soft px-4 py-3 text-sm text-danger">{error}</div>}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card className="space-y-4">
          <h2 className="text-base font-semibold text-ink-strong">{t("verif.qrTitle")}</h2>
          <form onSubmit={handleRedeemQr} className="space-y-3">
            <Input
              label={t("verif.qrLabel")}
              value={qrToken}
              onChange={(e) => setQrToken(e.target.value)}
              placeholder={t("verif.qrPlaceholder")}
            />
            <Button type="submit" variant="primary" disabled={busy || !qrToken.trim()}>
              {t("verif.redeem")}
            </Button>
          </form>
        </Card>

        <Card className="space-y-4">
          <h2 className="text-base font-semibold text-ink-strong">{t("verif.vouchTitle")}</h2>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={() => void handleRequestVouch()}>
              {t("verif.genVouch")}
            </Button>
            {myVouchCode && <Badge tone="emerald">{myVouchCode}</Badge>}
          </div>
          <form onSubmit={handleSubmitVouch} className="flex items-end gap-2">
            <div className="flex-1">
              <Input
                label={t("verif.vouchLabel")}
                value={vouchCode}
                onChange={(e) => setVouchCode(e.target.value)}
                placeholder={t("verif.vouchPlaceholder")}
              />
            </div>
            <Button type="submit" variant="primary" size="sm" disabled={busy || !vouchCode.trim()}>
              {t("verif.vouch")}
            </Button>
          </form>
        </Card>
      </div>

      <Card className="space-y-4">
        <h2 className="text-base font-semibold text-ink-strong">{t("verif.idTitle")}</h2>
        {!challenge ? (
          <Button type="button" variant="primary" disabled={busy} onClick={() => void handleStartId()}>
            {t("verif.startChallenge")}
          </Button>
        ) : (
          <form onSubmit={handleSubmitId} className="space-y-4">
            <p className="rounded-xl bg-cream-light p-3 text-sm font-semibold text-ink-strong">
              {t("verif.challengePrompt")} {challenge.prompt}
            </p>
            <div className="grid gap-4 sm:grid-cols-2">
              <Input
                label={t("verif.idPhoto")}
                type="file"
                accept="image/*"
                onChange={(e) => setIdFile(e.target.files?.[0] ?? null)}
                required
              />
              <Input
                label={t("verif.selfie")}
                type="file"
                accept="image/*"
                onChange={(e) => setSelfieFile(e.target.files?.[0] ?? null)}
                required
              />
            </div>
            <Button type="submit" variant="primary" disabled={busy || !idFile || !selfieFile}>
              {t("verif.submit")}
            </Button>
          </form>
        )}
      </Card>
    </div>
  );
}
