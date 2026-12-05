"use client";

import { useEffect, useState } from "react";
import { Lock } from "lucide-react";
import { Button, Card, Input } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import { ApiError, getKeyBag, putKeyBag } from "@/lib/api";
import {
  createKeyBagPayload,
  setUnlockedVaultKeys,
  unlockKeyBag,
} from "@/lib/crypto";
import { pinProblem } from "@/lib/safety/pin";
import type { KeyBagOut } from "@/types";

type Mode = "loading" | "unlock" | "setup" | "offline";

/**
 * PIN lock (FR-AUTH-2, FR-SAF-3). Unlocks the key bag in memory: the PIN opens the primary slot
 * or, if it is the duress PIN, the decoy slot (FR-SAF-4). Both look exactly the same here.
 */
export function LockScreen({ userId }: { userId: string }) {
  const { t } = useLocale();
  const [mode, setMode] = useState<Mode>("loading");
  const [bag, setBag] = useState<KeyBagOut | null>(null);
  const [pin, setPin] = useState("");
  const [confirm, setConfirm] = useState("");
  const [duress, setDuress] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    getKeyBag()
      .then((b) => {
        if (!active) return;
        setBag(b);
        setMode("unlock");
      })
      .catch((err) => {
        if (!active) return;
        setMode(err instanceof ApiError && err.status === 404 ? "setup" : "offline");
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleUnlock(e: React.FormEvent) {
    e.preventDefault();
    if (!bag || !pin) return;
    setBusy(true);
    setError(null);
    try {
      const keys = await unlockKeyBag(userId, bag, pin);
      setPin("");
      setUnlockedVaultKeys(keys);
    } catch {
      setError(t("lock.wrong"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSetup(e: React.FormEvent) {
    e.preventDefault();
    const problem = pinProblem(pin, confirm, duress);
    if (problem) {
      setError(t(problem));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const { payload, unlocked } = await createKeyBagPayload({
        userId,
        pin,
        duressPin: duress || undefined,
      });
      await putKeyBag(payload);
      setPin("");
      setConfirm("");
      setDuress("");
      setUnlockedVaultKeys(unlocked);
    } catch {
      setError(t("lock.offline"));
    } finally {
      setBusy(false);
    }
  }

  const setup = mode === "setup";

  return (
    <div className="mx-auto flex max-w-md flex-col items-center py-6 sm:py-12">
      <span className="flex h-14 w-14 items-center justify-center rounded-full bg-emerald-soft text-emerald-strong">
        <Lock size={24} aria-hidden="true" />
      </span>
      <h1 className="mt-5 text-center text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
        {setup ? t("lock.setupTitle") : t("lock.title")}
      </h1>
      <p className="mt-3 text-center text-sm text-ink-muted sm:text-base">
        {setup ? t("lock.setupSubtitle") : t("lock.subtitle")}
      </p>

      <Card className="mt-6 w-full">
        {mode === "loading" && <p className="text-sm text-ink-muted">{t("lock.opening")}</p>}

        {mode === "offline" && (
          <div className="space-y-4">
            <p role="alert" className="text-sm font-semibold text-ink-strong">
              {t("lock.offline")}
            </p>
            <Button className="w-full" onClick={() => window.location.reload()}>
              {t("lock.unlock")}
            </Button>
          </div>
        )}

        {mode === "unlock" && (
          <form onSubmit={handleUnlock} className="space-y-4">
            <Input
              label={t("lock.pin")}
              type="password"
              inputMode="text"
              autoComplete="off"
              autoFocus
              value={pin}
              onChange={(e) => setPin(e.target.value)}
              required
            />
            {error && (
              <p role="alert" className="text-sm font-semibold text-danger">
                {error}
              </p>
            )}
            <Button type="submit" className="w-full" disabled={busy || !pin}>
              {busy ? t("lock.checking") : t("lock.unlock")}
            </Button>
          </form>
        )}

        {setup && (
          <form onSubmit={handleSetup} className="space-y-4">
            <Input
              label={t("lock.newPin")}
              type="password"
              autoComplete="new-password"
              value={pin}
              onChange={(e) => setPin(e.target.value)}
              required
            />
            <Input
              label={t("lock.confirmPin")}
              type="password"
              autoComplete="new-password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              required
            />
            <Input
              label={t("lock.duressPin")}
              hint={t("lock.duressHint")}
              type="password"
              autoComplete="new-password"
              value={duress}
              onChange={(e) => setDuress(e.target.value)}
            />
            {error && (
              <p role="alert" className="text-sm font-semibold text-danger">
                {error}
              </p>
            )}
            <Button type="submit" className="w-full" disabled={busy}>
              {busy ? t("lock.creating") : t("lock.create")}
            </Button>
          </form>
        )}
      </Card>
    </div>
  );
}
