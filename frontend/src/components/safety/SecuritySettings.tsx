"use client";

import { useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { Button, Card, Input } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import { getKeyBag, putKeyBag } from "@/lib/api";
import {
  clearUnlockedVaultKeys,
  replaceAlternateSlot,
  rewrapOpenSlot,
  unlockKeyBag,
  type UnlockedVaultKeys,
} from "@/lib/crypto";
import {
  BACKGROUND_CHOICES_MS,
  IDLE_CHOICES_MS,
  getAutoLockPrefs,
  setAutoLockPrefs,
  subscribeAutoLockPrefs,
} from "@/lib/safety/autoLock";
import { pinProblem } from "@/lib/safety/pin";
import { PanicDialog } from "./PanicDialog";

const SELECT =
  "min-h-[44px] rounded-[12px] border-2 border-ink-strong/12 bg-white px-3 text-sm font-semibold text-ink-strong focus:border-emerald focus:outline-none";

function zero(keys: UnlockedVaultKeys) {
  keys.privateKey.fill(0);
  keys.senderHmacKey.fill(0);
}

/** FR-SAF-2..5 controls. Every key-bag change needs the current PIN and uses version CAS. */
export function SecuritySettings({ userId }: { userId: string }) {
  const { t } = useLocale();
  const prefs = useSyncExternalStore(subscribeAutoLockPrefs, getAutoLockPrefs, getAutoLockPrefs);
  const [panicOpen, setPanicOpen] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [currentPin, setCurrentPin] = useState("");
  const [newPin, setNewPin] = useState("");
  const [confirmPin, setConfirmPin] = useState("");
  const [duressCurrent, setDuressCurrent] = useState("");
  const [duressPin, setDuressPin] = useState("");

  const minutes = (ms: number) => t("settings.afterMinutes", { n: ms / 60_000 });

  /** Opens the key bag with a PIN; returns null (and a message) when it is not her PIN. */
  async function openWith(pin: string) {
    const bag = await getKeyBag();
    try {
      return { bag, keys: await unlockKeyBag(userId, bag, pin) };
    } catch {
      setNote(t("settings.wrongPin"));
      return null;
    }
  }

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setNote(null);
    try {
      await task();
    } catch {
      setNote(t("settings.failed"));
    } finally {
      setBusy(false);
    }
  }

  function handleChangePin(e: React.FormEvent) {
    e.preventDefault();
    const problem = pinProblem(newPin, confirmPin);
    if (problem) return setNote(t(problem));
    void run(async () => {
      const opened = await openWith(currentPin);
      if (!opened) return;
      // Re-wraps the slot this PIN opens: under the duress PIN that is the decoy slot only.
      await putKeyBag(await rewrapOpenSlot(opened.bag, opened.keys, newPin));
      zero(opened.keys);
      setCurrentPin("");
      setNewPin("");
      setConfirmPin("");
      setNote(t("settings.pinChanged"));
    });
  }

  function handleDuress(remove: boolean) {
    if (!remove) {
      const problem = pinProblem(duressCurrent, duressCurrent, duressPin);
      if (problem) return setNote(t(problem));
    }
    void run(async () => {
      const opened = await openWith(duressCurrent);
      if (!opened) return;
      // Opened with the duress PIN: there is no third slot, so nothing changes, and the screen
      // must look exactly as it does in the real vault (FR-SAF-4).
      if (opened.keys.slot === "primary") {
        await putKeyBag(await replaceAlternateSlot(opened.bag, remove ? undefined : duressPin));
      }
      zero(opened.keys);
      setDuressCurrent("");
      setDuressPin("");
      setNote(remove ? t("settings.duressRemoved") : t("settings.duressSaved"));
    });
  }

  return (
    <>
      {note && (
        <div role="status" className="rounded-xl bg-ink-strong px-4 py-3 text-sm font-semibold text-white">
          {note}
        </div>
      )}

      <Card title={t("settings.lockTitle")} description={t("settings.prefsNote")}>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block space-y-1.5">
            <span className="block text-sm font-bold text-ink-strong">{t("settings.idle")}</span>
            <select
              className={SELECT}
              value={prefs.idleMs}
              onChange={(e) => setAutoLockPrefs({ ...prefs, idleMs: Number(e.target.value) })}
            >
              {IDLE_CHOICES_MS.map((ms) => (
                <option key={ms} value={ms}>
                  {minutes(ms)}
                </option>
              ))}
            </select>
          </label>
          <label className="block space-y-1.5">
            <span className="block text-sm font-bold text-ink-strong">{t("settings.background")}</span>
            <select
              className={SELECT}
              value={prefs.backgroundMs === null ? "never" : String(prefs.backgroundMs)}
              onChange={(e) =>
                setAutoLockPrefs({
                  ...prefs,
                  backgroundMs: e.target.value === "never" ? null : Number(e.target.value),
                })
              }
            >
              {BACKGROUND_CHOICES_MS.map((ms) => (
                <option key={String(ms)} value={ms === null ? "never" : String(ms)}>
                  {ms === null ? t("settings.never") : ms === 0 ? t("settings.immediately") : minutes(ms)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <Button variant="secondary" size="sm" className="mt-4" onClick={() => clearUnlockedVaultKeys()}>
          {t("settings.lockNow")}
        </Button>
      </Card>

      <Card title={t("settings.pinTitle")}>
        <form onSubmit={handleChangePin} className="grid gap-4 sm:grid-cols-3">
          <Input label={t("settings.currentPin")} type="password" autoComplete="current-password" value={currentPin} onChange={(e) => setCurrentPin(e.target.value)} required />
          <Input label={t("settings.newPin")} type="password" autoComplete="new-password" value={newPin} onChange={(e) => setNewPin(e.target.value)} required />
          <Input label={t("settings.confirmPin")} type="password" autoComplete="new-password" value={confirmPin} onChange={(e) => setConfirmPin(e.target.value)} required />
          <div className="sm:col-span-3">
            <Button type="submit" disabled={busy}>
              {t("settings.savePin")}
            </Button>
          </div>
        </form>
      </Card>

      <Card title={t("settings.duressTitle")} description={t("settings.duressExplain")}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label={t("settings.currentPin")} type="password" autoComplete="current-password" value={duressCurrent} onChange={(e) => setDuressCurrent(e.target.value)} />
          <Input label={t("settings.duressPin")} type="password" autoComplete="new-password" value={duressPin} onChange={(e) => setDuressPin(e.target.value)} />
        </div>
        <p className="mt-3 text-xs font-semibold text-ink-muted">{t("settings.duressWarn")}</p>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button disabled={busy} onClick={() => handleDuress(false)}>
            {t("settings.duressSave")}
          </Button>
          <Button variant="secondary" disabled={busy || !duressCurrent} onClick={() => handleDuress(true)}>
            {t("settings.duressRemove")}
          </Button>
        </div>
      </Card>

      <Card title={t("settings.disguiseTitle")} description={t("settings.disguiseExplain")}>
        <ol className="list-decimal space-y-1.5 pl-5 text-sm text-ink">
          <li>{t("settings.disguiseStep1")}</li>
          <li>{t("settings.disguiseStep2")}</li>
          <li>{t("settings.disguiseStep3")}</li>
        </ol>
        <Link
          href="/calendar"
          className="mt-4 inline-flex min-h-[46px] items-center rounded-[14px] bg-emerald px-5 text-sm font-bold text-white hover:bg-emerald-strong"
        >
          {t("settings.openCalendar")}
        </Link>
      </Card>

      <Card title={t("settings.panicTitle")} description={t("settings.panicExplain")}>
        <Button variant="danger" onClick={() => setPanicOpen(true)}>
          {t("panic.open")}
        </Button>
      </Card>

      <PanicDialog open={panicOpen} onClose={() => setPanicOpen(false)} />
    </>
  );
}
