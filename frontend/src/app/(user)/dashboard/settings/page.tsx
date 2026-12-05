"use client";

import { asConsentPurposes } from "@/lib/api/narrow";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/hooks/useAuth";
import { useAccessibility } from "@/hooks/useAccessibility";
import { useLocale } from "@/hooks/useLocale";
import { InstallAppButton, LanguageSwitcher } from "@/components/layout";
import { SecuritySettings } from "@/components/safety/SecuritySettings";
import { Button, Card, Modal } from "@/components/ui";
import {
  deleteAccount,
  getConsents,
  listSessions,
  revokeSession,
  setConsent,
  updateMe,
} from "@/lib/api";
import { clearLegacyAuthCookies } from "@/lib/auth/session";
import { clearUnlockedVaultKeys } from "@/lib/crypto";
import type { ConsentPurpose, Locale, SessionOut } from "@/types";

const CONSENT_PURPOSES: ConsentPurpose[] = [
  "deep_check",
  "ocr_fallback",
  "llm_image",
  "telegram_ingest",
  "insights",
  "advocate_share",
];

export default function SettingsPage() {
  const router = useRouter();
  const { locale, setLocale, t } = useLocale();
  const { textScale, simpleMode, setTextScale, setSimpleMode } = useAccessibility();
  const { session } = useAuth();

  const [granted, setGranted] = useState<ConsentPurpose[]>([]);
  const [available, setAvailable] = useState<ConsentPurpose[]>([]);
  const [sessions, setSessions] = useState<SessionOut[]>([]);
  const [ethiopianCalendar, setEthiopianCalendar] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    Promise.all([getConsents(), listSessions()])
      .then(([c, s]) => {
        setGranted(asConsentPurposes(c.granted));
        setAvailable(asConsentPurposes(c.available));
        setSessions(s);
      })
      .catch(() => {
        // Offline or preview
      });
  }, []);

  const consentLabel = (p: ConsentPurpose) => (CONSENT_PURPOSES.includes(p) ? t(`set.consent.${p}`) : p);

  async function handleLocaleChange(next: Locale) {
    setLocale(next);
    try {
      await updateMe({ language: next });
      setNotice(t("set.languageSaved"));
    } catch {
      // Local change already persisted
    }
  }

  async function handleToggleConsent(purpose: ConsentPurpose) {
    const currentlyGranted = granted.includes(purpose);
    try {
      const updated = await setConsent(purpose, !currentlyGranted);
      setGranted(asConsentPurposes(updated.granted));
      setNotice(
        t(!currentlyGranted ? "set.consentGranted" : "set.consentRevoked", { purpose: consentLabel(purpose) }),
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : t("set.consentFailed"));
    }
  }

  async function handleRevokeSession(id: string) {
    try {
      await revokeSession(id);
      setSessions((prev) => prev.filter((s) => s.id !== id));
    } catch (err) {
      setNotice(err instanceof Error ? err.message : t("set.sessionFailed"));
    }
  }

  async function handleConfirmDelete() {
    setBusy(true);
    try {
      await deleteAccount();
    } finally {
      clearUnlockedVaultKeys();
      clearLegacyAuthCookies();
      setBusy(false);
      setDeleteOpen(false);
      router.push("/");
      router.refresh();
    }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("dash.nav.settingsPrivacy")}
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">{t("set.subtitle")}</p>
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald/25 bg-emerald-soft px-4 py-2.5 text-xs font-medium text-emerald-strong">
          {notice}
        </div>
      )}

      {session && <SecuritySettings userId={session.userId} />}

      <Card title={t("pwa.cardTitle")}>
        <div className="space-y-3">
          <p className="text-sm text-ink-muted">{t("pwa.cardHint")}</p>
          <InstallAppButton />
          <p className="text-sm text-ink-muted">
            {t("pwa.hiddenHint")}{" "}
            <a href="/calendar" className="font-semibold text-emerald-strong underline">
              {t("pwa.hiddenLink")}
            </a>
          </p>
        </div>
      </Card>

      <Card title={t("set.langCalendar")}>
        <div className="space-y-4">
          <div className="flex items-center justify-between gap-4">
            <div>
              <p className="text-sm font-semibold text-ink-strong">
                {t("set.interfaceLang")}
              </p>
              <p className="text-xs text-ink-muted">
                {t("set.langList")}
              </p>
            </div>
            <LanguageSwitcher locale={locale} onChange={handleLocaleChange} />
          </div>

          <div className="flex items-center justify-between gap-4 border-t border-line/60 pt-4">
            <div>
              <p className="text-sm font-semibold text-ink-strong">
                {t("set.ethCalendar")}
              </p>
              <p className="text-xs text-ink-muted">
                {t("set.ethCalendarHint")}
              </p>
            </div>
            <Button
              variant={ethiopianCalendar ? "accent" : "secondary"}
              size="sm"
              onClick={() => setEthiopianCalendar((prev) => !prev)}
            >
              {ethiopianCalendar ? t("set.enabled") : t("set.off")}
            </Button>
          </div>
        </div>
      </Card>

      <Card title={t("set.permissions")}>
        {available.length === 0 ? (
          <p className="text-xs text-ink-muted">
            {t("set.signInPermissions")}
          </p>
        ) : (
          <div className="space-y-3">
            {available.map((purpose) => {
              const active = granted.includes(purpose);
              return (
                <div
                  key={purpose}
                  className="flex items-center justify-between gap-4 border-b border-line/50 pb-3 last:border-b-0 last:pb-0"
                >
                  <div>
                    <p className="text-sm font-semibold text-ink-strong">
                      {consentLabel(purpose)}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant={active ? "accent" : "secondary"}
                    onClick={() => handleToggleConsent(purpose)}
                  >
                    {active ? t("set.granted") : t("set.off")}
                  </Button>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      <Card title={t("set.sessions")}>
        <div className="space-y-3">
          {sessions.map((s) => (
            <div
              key={s.id}
              className="flex items-center justify-between gap-3 rounded-xl border border-line/60 bg-cream-subtle px-3 py-2 text-xs"
            >
              <div>
                <p className="font-semibold text-ink-strong">
                  {s.device_label || t("set.device")}{" "}
                  {s.current ? t("set.currentSession") : ""}
                </p>
                <p className="text-ink-muted">
                  {t("set.lastActive", { when: new Date(s.last_seen_at).toLocaleString() })}
                </p>
              </div>
              {!s.current && (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => handleRevokeSession(s.id)}
                >
                  {t("set.revoke")}
                </Button>
              )}
            </div>
          ))}
        </div>
      </Card>

      <Card className="space-y-4">
        <div>
          <h2 className="text-base font-semibold text-ink-strong">
            {t("set.reading")}
          </h2>
          <p className="text-xs text-ink-muted">
            {t("set.readingHint")}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {(
            [
              ["normal", "set.scaleNormal"],
              ["large", "set.scaleLarge"],
              ["xlarge", "set.scaleXlarge"],
            ] as const
          ).map(([scale, label]) => (
            <Button
              key={scale}
              type="button"
              size="sm"
              variant={textScale === scale ? "primary" : "secondary"}
              onClick={() => setTextScale(scale)}
            >
              {t(label)}
            </Button>
          ))}
        </div>
        <label className="flex min-h-11 cursor-pointer items-center gap-3 text-sm text-ink-strong">
          <input
            type="checkbox"
            checked={simpleMode}
            onChange={(e) => setSimpleMode(e.target.checked)}
            className="h-5 w-5 accent-emerald"
          />
          {t("set.simpleMode")}
        </label>
      </Card>

      <Card className="border-danger/20 bg-danger-soft">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-ink-strong">
              {t("set.deleteTitle")}
            </h2>
            <p className="text-xs text-ink-muted">
              {t("set.deleteHint")}
            </p>
          </div>
          <Button variant="danger" onClick={() => setDeleteOpen(true)}>
            {t("set.deleteEverything")}
          </Button>
        </div>
      </Card>

      <Modal
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title={t("set.confirmDelete")}
      >
        <div className="space-y-4">
          <p className="text-sm text-ink-muted">
            {t("set.cannotUndo")}
          </p>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button variant="secondary" onClick={() => setDeleteOpen(false)}>
              {t("panic.cancel")}
            </Button>
            <Button
              variant="danger"
              disabled={busy}
              onClick={handleConfirmDelete}
            >
              {busy ? t("dh.deleting") : t("set.deleteConfirm")}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
