"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCircle2, ShieldCheck } from "lucide-react";
import {
  getDevOutbox,
  putKeyBag,
  registerWithCode,
  requestOtp,
  verifyOtp,
} from "@/lib/api";
import {
  createKeyBagPayload,
  deriveCodeSecret,
  setUnlockedVaultKeys,
} from "@/lib/crypto";
import { Badge, Button, Card, Input } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import { pinProblem } from "@/lib/safety/pin";

type RegMode = "code" | "otp";

export default function RegisterPage() {
  const router = useRouter();
  const { locale, t } = useLocale();
  const [mode, setMode] = useState<RegMode>("code");
  const [phone, setPhone] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [otpCode, setOtpCode] = useState("");
  const [phrase, setPhrase] = useState("");
  const [vaultPin, setVaultPin] = useState("");
  const [duressPin, setDuressPin] = useState("");
  const [issuedCode, setIssuedCode] = useState<string | null>(null);
  const [codeAcknowledged, setCodeAcknowledged] = useState(false);
  const [devHint, setDevHint] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const errorRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (error) errorRef.current?.focus();
  }, [error]);

  async function provisionVaultKeyBag(userId: string) {
    const pinToUse = vaultPin.trim() || phrase.trim();
    if (!pinToUse) return;
    const { payload, unlocked } = await createKeyBagPayload({
      userId,
      pin: pinToUse,
      duressPin: duressPin.trim() || undefined,
    });
    await putKeyBag(payload);
    setUnlockedVaultKeys(unlocked);
  }

  async function handleCodeSignup(e: React.FormEvent) {
    e.preventDefault();
    if (!phrase.trim() || !vaultPin.trim()) return;
    const problem = pinProblem(vaultPin, vaultPin, duressPin.trim());
    if (problem) {
      setError(t(problem));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const secret = await deriveCodeSecret(phrase);
      const reg = await registerWithCode({ secret, language: locale });
      setIssuedCode(reg.account_code);
      try {
        await provisionVaultKeyBag(reg.id);
      } catch {
        setError(
          t("auth.vaultSetupIncomplete"),
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t("auth.codeCreateFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleOtpSignup(e: React.FormEvent) {
    e.preventDefault();
    // The vault PIN is optional here: without one, the lock screen asks for it on first open.
    const problem = vaultPin.trim() ? pinProblem(vaultPin, vaultPin, duressPin.trim()) : null;
    if (problem) {
      setError(t(problem));
      return;
    }
    setBusy(true);
    setError(null);
    setDevHint(null);
    try {
      if (!otpSent) {
        await requestOtp({ phone: phone.trim(), language: locale });
        setOtpSent(true);
        try {
          const outbox = await getDevOutbox();
          const latest = [...outbox].reverse().find((m) => m.text);
          if (latest) setDevHint(`Dev outbox (${latest.to}): ${latest.text}`);
        } catch {
          // Disabled in prod
        }
      } else {
        const me = await verifyOtp({
          phone: phone.trim(),
          code: otpCode.trim(),
        });
        await provisionVaultKeyBag(me.id);
        router.push("/dashboard");
        router.refresh();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t("auth.otpVerifyFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-xl space-y-6 py-4">
      <div>
        <Badge tone="emerald">
          <ShieldCheck size={12} /> {t("auth.noIdBadge")}
        </Badge>
        <h1 className="mt-2 text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("auth.registerTitle")}
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">{t("auth.registerSubtitle")}</p>
      </div>

      {issuedCode ? (
        <Card className="space-y-4 py-6">
          <CheckCircle2 size={36} className="mx-auto text-emerald" />
          <h2 className="text-center text-xl font-bold text-ink-strong">
            {t("auth.saveCodeHeading")}
          </h2>
          <p className="text-sm leading-relaxed text-ink-muted">
            {t("auth.saveCodeBody")}
          </p>
          <p className="rounded-xl border border-line bg-cream-subtle py-3 text-center font-mono text-lg font-bold tracking-widest text-ink-strong select-all">
            {issuedCode}
          </p>
          {error && (
            <div
              ref={errorRef}
              tabIndex={-1}
              role="alert"
              className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm font-medium text-danger"
            >
              {error}
            </div>
          )}
          <label className="flex items-start gap-3 rounded-xl border border-line p-3 text-sm text-ink-strong">
            <input
              type="checkbox"
              className="mt-1 size-4 accent-emerald"
              checked={codeAcknowledged}
              onChange={(event) => setCodeAcknowledged(event.target.checked)}
            />
            <span>{t("auth.savedAck")}</span>
          </label>
          <Button
            variant="primary"
            className="w-full"
            disabled={!codeAcknowledged}
            onClick={() => {
              router.push("/dashboard");
              router.refresh();
            }}
          >
            {t("auth.continueDashboard")}
          </Button>
        </Card>
      ) : (
        <Card className="space-y-5">
          <div>
            <h2 className="text-lg font-semibold text-ink-strong">
              {t("auth.chooseHowTitle")}
            </h2>
            <p className="mt-1 text-sm leading-relaxed text-ink-muted">
              {t("auth.chooseHowBody")}
            </p>
          </div>

          <div
            className="flex flex-wrap gap-2"
            role="group"
            aria-label={t("auth.chooseSignupMethod")}
          >
            <Button
              type="button"
              size="sm"
              variant={mode === "code" ? "primary" : "secondary"}
              aria-pressed={mode === "code"}
              onClick={() => {
                setMode("code");
                setError(null);
              }}
            >
              {t("auth.codeAccount")}
            </Button>
            <Button
              type="button"
              size="sm"
              variant={mode === "otp" ? "primary" : "secondary"}
              aria-pressed={mode === "otp"}
              onClick={() => {
                setMode("otp");
                setError(null);
              }}
            >
              {t("auth.otpAccount")}
            </Button>
          </div>

          <div className="rounded-xl border border-emerald/20 bg-emerald-soft/40 p-3.5 text-sm leading-relaxed text-ink-strong">
            {mode === "code" ? (
              <>
                <strong>{t("auth.codeExplainTitle")}</strong> {t("auth.codeExplainBody")}
              </>
            ) : (
              <>
                <strong>{t("auth.otpExplainTitle")}</strong> {t("auth.otpExplainBody")}
              </>
            )}
          </div>

          {error && (
            <div
              ref={errorRef}
              tabIndex={-1}
              role="alert"
              className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm font-medium text-danger"
            >
              {error}
            </div>
          )}

          {devHint && (
            <div className="rounded-xl border border-emerald/25 bg-emerald-soft/60 px-3.5 py-2.5 text-xs font-medium text-emerald-strong">
              {devHint}
            </div>
          )}

          {mode === "code" ? (
            <form onSubmit={handleCodeSignup} className="space-y-4">
              <Input
                id="login-phrase"
                label={t("auth.passphraseLabel")}
                type="password"
                autoComplete="new-password"
                value={phrase}
                onChange={(e) => setPhrase(e.target.value)}
                hint={t("auth.passphraseSignupHint")}
                required
              />
              <Input
                id="vault-pin"
                label={t("auth.vaultPinLabel")}
                type="password"
                autoComplete="new-password"
                value={vaultPin}
                onChange={(e) => setVaultPin(e.target.value)}
                hint={t("auth.vaultPinSignupHint")}
                required
              />
              <Input
                id="duress-pin"
                label={t("auth.duressLabel")}
                type="password"
                autoComplete="new-password"
                value={duressPin}
                onChange={(e) => setDuressPin(e.target.value)}
                hint={t("auth.duressSignupHint")}
              />
              <Button
                type="submit"
                variant="primary"
                className="w-full"
                disabled={busy}
              >
                {busy ? t("auth.settingUp") : t("auth.createAccountBtn")}
              </Button>
            </form>
          ) : (
            <form onSubmit={handleOtpSignup} className="space-y-4">
              <Input
                id="register-phone"
                label={t("auth.phoneNumber")}
                type="tel"
                placeholder="+2519..."
                autoComplete="tel"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                required
              />
              {otpSent && (
                <Input
                  id="register-otp"
                  label={t("auth.smsCode")}
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  value={otpCode}
                  onChange={(e) => setOtpCode(e.target.value)}
                  required
                />
              )}
              <Input
                id="otp-vault-pin"
                label={t("auth.vaultPinLabelOptional")}
                type="password"
                autoComplete="new-password"
                value={vaultPin}
                onChange={(e) => setVaultPin(e.target.value)}
                hint={t("auth.vaultPinOtpSignupHint")}
                required
              />
              <Button
                type="submit"
                variant="primary"
                className="w-full"
                disabled={busy}
              >
                {otpSent ? t("auth.verifyPhoneFinish") : t("auth.sendSmsCode")}
              </Button>
            </form>
          )}

          <p className="border-t border-line/60 pt-4 text-sm leading-relaxed text-ink-muted">
            {t("auth.startsPrivate")}
          </p>
        </Card>
      )}
    </div>
  );
}
