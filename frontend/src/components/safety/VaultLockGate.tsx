"use client";

import { useEffect, useSyncExternalStore } from "react";
import Link from "next/link";
import { useAuth } from "@/hooks/useAuth";
import { useLocale } from "@/hooks/useLocale";
import {
  clearUnlockedVaultKeys,
  getUnlockedVaultKeys,
  subscribeVaultKeys,
} from "@/lib/crypto";
import {
  getAutoLockPrefs,
  lockReason,
  subscribeAutoLockPrefs,
  type ActivityState,
} from "@/lib/safety/autoLock";
import { LockScreen } from "./LockScreen";

const ACTIVITY_EVENTS = ["pointerdown", "keydown", "touchstart", "wheel"] as const;
const CHECK_EVERY_MS = 5_000;

/**
 * Signed-in screens render only while the vault is unlocked (FR-AUTH-2). Locking unmounts them,
 * so decrypted text held in page state is dropped with the keys (CLAUDE.md rule 3).
 */
export function VaultLockGate({ children }: { children: React.ReactNode }) {
  const { session, loading } = useAuth();
  const { t } = useLocale();
  const keys = useSyncExternalStore(
    subscribeVaultKeys,
    () => getUnlockedVaultKeys(),
    () => null,
  );
  const prefs = useSyncExternalStore(subscribeAutoLockPrefs, getAutoLockPrefs, getAutoLockPrefs);
  const unlocked = Boolean(keys && session && keys.userId === session.userId);

  useEffect(() => {
    if (!unlocked) return;
    const state: ActivityState = { lastActivityAt: Date.now(), hiddenSince: null };
    const check = () => {
      if (lockReason(state, prefs, Date.now())) clearUnlockedVaultKeys();
    };
    const onActivity = () => {
      state.lastActivityAt = Date.now();
    };
    const onVisibility = () => {
      if (document.visibilityState === "hidden") {
        state.hiddenSince = Date.now();
        check(); // locks at once when "immediately" is chosen
      } else {
        check(); // timers do not run reliably in the background
        state.hiddenSince = null;
        state.lastActivityAt = Date.now();
      }
    };
    for (const name of ACTIVITY_EVENTS) window.addEventListener(name, onActivity, { passive: true });
    document.addEventListener("visibilitychange", onVisibility);
    const timer = window.setInterval(check, CHECK_EVERY_MS);
    return () => {
      for (const name of ACTIVITY_EVENTS) window.removeEventListener(name, onActivity);
      document.removeEventListener("visibilitychange", onVisibility);
      window.clearInterval(timer);
    };
  }, [unlocked, prefs]);

  if (loading) {
    return <p className="py-12 text-center text-sm text-ink-muted">{t("lock.opening")}</p>;
  }
  if (!session) {
    return (
      <div className="py-12 text-center">
        <p className="text-base font-bold text-ink-strong">{t("lock.sessionEnded")}</p>
        <Link
          href="/login"
          className="mt-4 inline-flex min-h-[46px] items-center rounded-[14px] bg-emerald px-5 text-sm font-bold text-white hover:bg-emerald-strong"
        >
          {t("lock.signIn")}
        </Link>
      </div>
    );
  }
  if (!unlocked) return <LockScreen userId={session.userId} />;
  return <>{children}</>;
}
