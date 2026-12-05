"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  ApiError,
  getDevOutbox,
  getKeyBag,
  loginWithCode,
  putKeyBag,
  requestOtp,
  verifyOtp,
} from "@/lib/api";
import {
  ROLE_COOKIE_NAME,
  SESSION_COOKIE_NAME,
  VERIFIED_COOKIE_NAME,
} from "@/lib/auth/session";
import {
  createKeyBagPayload,
  deriveCodeSecret,
  setUnlockedVaultKeys,
  unlockKeyBag,
} from "@/lib/crypto";
import { Badge, Button, Card, Input } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";

type AuthMode = "otp" | "code";

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const nextPath = searchParams.get("next");
  const { t } = useLocale();

  const [mode, setMode] = useState<AuthMode>("otp");
  const [phone, setPhone] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [otp, setOtp] = useState("");
  const [accountCode, setAccountCode] = useState("");
  const [phrase, setPhrase] = useState("");
  const [vaultPin, setVaultPin] = useState("");
  const [devHint, setDevHint] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const errorRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (error) errorRef.current?.focus();
  }, [error]);

  async function maybeUnlockVault(userId: string) {
    if (!vaultPin.trim()) return;
    try {
      const bag = await getKeyBag();
      const unlocked = await unlockKeyBag(userId, bag, vaultPin);
      setUnlockedVaultKeys(unlocked);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        const created = await createKeyBagPayload({ userId, pin: vaultPin });
        await putKeyBag(created.payload);
        setUnlockedVaultKeys(created.unlocked);
      } else {
        throw err;
      }
    }
  }

  async function handleSendOtp() {
    setBusy(true);
    setError(null);
    setDevHint(null);
    try {
      await requestOtp({ phone: phone.trim() });
      setOtpSent(true);
      try {
        const outbox = await getDevOutbox();
        const latest = [...outbox].reverse().find((m) => m.text);
        if (latest) setDevHint(`Dev outbox (${latest.to}): ${latest.text}`);
      } catch {
        // Prod disables /dev/outbox
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t("auth.otpSendFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleOtpLogin(e: React.FormEvent) {
    e.preventDefault();
    if (!otpSent) {
      await handleSendOtp();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const me = await verifyOtp({ phone: phone.trim(), code: otp.trim() });
      await maybeUnlockVault(me.id);
      const destination =
        nextPath && nextPath.startsWith("/dashboard") ? nextPath : "/dashboard";
      router.push(destination);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("auth.otpInvalid"));
    } finally {
      setBusy(false);
    }
  }

  async function handleCodeLogin(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      // Same derivation as registration: the account code does not exist yet when the secret is
      // first made, so it must not be part of the salt (otherwise every sign-in is refused).
      const secret = await deriveCodeSecret(phrase);
      const me = await loginWithCode({
        account_code: accountCode.trim(),
        secret,
      });
      await maybeUnlockVault(me.id);
      const destination =
        nextPath && nextPath.startsWith("/dashboard") ? nextPath : "/dashboard";
      router.push(destination);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("auth.signInFailed"));
    } finally {
      setBusy(false);
    }
  }

  function handleStaticAdminSignIn() {
    document.cookie = `${SESSION_COOKIE_NAME}=demo-advocate; path=/; SameSite=Lax`;
    document.cookie = `${ROLE_COOKIE_NAME}=advocate; path=/; SameSite=Lax`;
    document.cookie = `${VERIFIED_COOKIE_NAME}=true; path=/; SameSite=Lax`;
    const destination =
      nextPath && nextPath.startsWith("/admin") ? nextPath : "/admin";
    router.push(destination);
    router.refresh();
  }

  return (
    <Card className="space-y-5">
      <div className="space-y-3">
        <Badge tone="emerald">{t("auth.privateSignIn")}</Badge>
        <p className="text-sm leading-relaxed text-ink-muted">
          {t("auth.chooseMethodHint")}
        </p>
        <div
          className="flex flex-wrap gap-1.5"
          role="group"
          aria-label={t("auth.chooseMethod")}
        >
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
            {t("auth.phoneOtp")}
          </Button>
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
            {t("auth.accountCode")}
          </Button>
        </div>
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

      {mode === "otp" ? (
        <form onSubmit={handleOtpLogin} className="space-y-4">
          <Input
            id="login-phone"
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
              id="login-otp"
              label={t("auth.smsCode")}
              inputMode="numeric"
              autoComplete="one-time-code"
              value={otp}
              onChange={(e) => setOtp(e.target.value)}
              required
            />
          )}
          <Input
            id="login-vault-pin"
            label={t("auth.vaultPinOptional")}
            type="password"
            autoComplete="current-password"
            value={vaultPin}
            onChange={(e) => setVaultPin(e.target.value)}
            hint={t("auth.vaultPinOtpHint")}
          />
          <Button
            type="submit"
            variant="primary"
            size="lg"
            className="w-full"
            disabled={busy}
          >
            {otpSent ? t("auth.verifyCodeSignIn") : t("auth.textMeCode")}
          </Button>
          <p className="text-xs leading-relaxed text-ink-muted">
            {t("auth.smsNote")}
          </p>
        </form>
      ) : (
        <form onSubmit={handleCodeLogin} className="space-y-4">
          <Input
            id="account-code"
            label={t("auth.accountCodeLabel")}
            placeholder="XXXX-XXXX-XXXX-XXXX"
            autoComplete="username"
            value={accountCode}
            onChange={(e) => setAccountCode(e.target.value)}
            hint={t("auth.accountCodeHint")}
            required
          />
          <Input
            id="account-phrase"
            label={t("auth.passphraseLabel")}
            type="password"
            autoComplete="current-password"
            value={phrase}
            onChange={(e) => setPhrase(e.target.value)}
            hint={t("auth.passphraseLoginHint")}
            required
          />
          <Input
            id="code-vault-pin"
            label={t("auth.vaultPinOptional")}
            type="password"
            autoComplete="current-password"
            value={vaultPin}
            onChange={(e) => setVaultPin(e.target.value)}
            hint={t("auth.vaultPinCodeHint")}
          />
          <Button
            type="submit"
            variant="primary"
            size="lg"
            className="w-full"
            disabled={busy}
          >
            {t("auth.signInWithCode")}
          </Button>
          <p className="text-xs leading-relaxed text-ink-muted">
            {t("auth.noRecovery")}
          </p>
        </form>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/60 pt-4 text-xs text-ink-muted">
        <Link href="/register" className="font-semibold text-pink underline">
          {t("auth.createAccount")}
        </Link>
        <button
          type="button"
          onClick={handleStaticAdminSignIn}
          className="cursor-pointer font-semibold text-emerald hover:underline"
        >
          {t("auth.adminPreview")}
        </button>
      </div>
    </Card>
  );
}

export default function LoginPage() {
  const { t } = useLocale();
  return (
    <div className="mx-auto max-w-md space-y-6 py-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("auth.signInTitle")}
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">{t("auth.signInSubtitle")}</p>
      </div>

      <Suspense fallback={<Card>{t("auth.loadingForm")}</Card>}>
        <LoginForm />
      </Suspense>
    </div>
  );
}
