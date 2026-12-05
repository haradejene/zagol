"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import {
  createTelegramLinkCode,
  getTelegramStatus,
  unlinkTelegram,
  type TelegramStatusOut,
} from "@/lib/api/telegram";
import { loadTemplates, templateText, type TemplatePack } from "@/lib/content";

/**
 * Telegram bot link (F8, FR-TG-1, FR-TG-7). She links with a one-time code sent as
 * `/start <code>`; the server returns only linked/unlinked, never her Telegram id.
 */
export default function TelegramPage() {
  const { locale, t } = useLocale();
  const [status, setStatus] = useState<TelegramStatusOut | null>(null);
  const [statusError, setStatusError] = useState(false);
  const [code, setCode] = useState<{ code: string; expiresAt: number } | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [busy, setBusy] = useState(false);
  const [confirmUnlink, setConfirmUnlink] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const [packs, setPacks] = useState<{ own: TemplatePack; en: TemplatePack } | null>(null);
  useEffect(() => {
    Promise.all([loadTemplates(locale), loadTemplates("en")])
      .then(([own, en]) => setPacks({ own, en }))
      .catch(() => setPacks(null));
  }, [locale]);
  const e2ee = packs && templateText(packs.own, packs.en, "telegram", "e2ee_notice")?.text;

  const refresh = useCallback(() => {
    getTelegramStatus()
      .then((s) => {
        setStatus(s);
        setStatusError(false);
        if (s.linked) setCode(null);
      })
      .catch(() => setStatusError(true));
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Countdown for the code; it expires on the server after 10 minutes.
  useEffect(() => {
    if (!code) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [code]);
  const secondsLeft = code ? Math.max(0, Math.round((code.expiresAt - now) / 1000)) : 0;

  async function handleNewCode() {
    setBusy(true);
    setNote(null);
    try {
      const out = await createTelegramLinkCode();
      setCode({ code: out.code, expiresAt: Date.now() + out.expires_in * 1000 });
      setNow(Date.now());
    } catch {
      setNote(t("tg.codeFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleUnlink() {
    setBusy(true);
    setNote(null);
    try {
      await unlinkTelegram();
      setConfirmUnlink(false);
      setNote(t("tg.unlinked"));
      refresh();
    } catch {
      setNote(t("tg.unlinkFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function copyCode() {
    if (!code) return;
    try {
      await navigator.clipboard.writeText(`/start ${code.code}`);
      setNote(t("tg.copied"));
    } catch {
      setNote(null);
    }
  }

  const linked = status?.linked ?? false;
  const bot = status?.bot_username ?? null;

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">{t("dash.nav.telegram")}</h1>
          <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">
            {t("tg.subtitle")}
          </p>
        </div>
        <Badge tone={linked ? "emerald" : "cream"}>
          {status === null ? (statusError ? t("tg.unknown") : t("tg.checking")) : linked ? t("tg.linked") : t("tg.notLinked")}
        </Badge>
      </div>

      <div className="rounded-2xl border border-line bg-cream/45 p-4 text-sm text-ink-strong">
        {t("tg.onlySees")}
        {e2ee && <span className="mt-1 block">{e2ee}</span>}
      </div>

      {statusError && (
        <p role="status" className="text-sm text-ink-muted">
          {t("tg.statusError")}{" "}
          <button type="button" className="font-semibold underline" onClick={refresh}>
            {t("tg.tryAgain")}
          </button>
        </p>
      )}

      {linked ? (
        <Card title={t("tg.linked")}>
          <div className="space-y-4 text-[15px] text-ink-strong">
            <p>
              {status?.linked_at
                ? t("tg.linkedSince", { date: new Date(status.linked_at).toLocaleDateString() })
                : t("tg.linkedNow")}{" "}
              {t("tg.forwardHint")}
            </p>
            {confirmUnlink ? (
              <div className="space-y-3 rounded-xl border border-line bg-cream-subtle p-4">
                <p>{t("tg.unlinkConfirm")}</p>
                <div className="flex flex-wrap gap-2">
                  <Button variant="danger" size="sm" disabled={busy} onClick={handleUnlink}>
                    {t("tg.unlinkNow")}
                  </Button>
                  <Button variant="secondary" size="sm" onClick={() => setConfirmUnlink(false)}>
                    {t("tg.keepLinked")}
                  </Button>
                </div>
              </div>
            ) : (
              <Button variant="secondary" size="sm" onClick={() => setConfirmUnlink(true)}>
                {t("tg.unlink")}
              </Button>
            )}
          </div>
        </Card>
      ) : (
        <Card title={t("tg.linkTitle")}>
          <div className="space-y-4 text-[15px] text-ink-strong">
            <ol className="list-decimal space-y-1 pl-5">
              <li>{t("tg.step1")}</li>
              <li>{t("tg.step2", { bot: bot ? ` (@${bot})` : "" })}</li>
              <li>{t("tg.step3")}</li>
            </ol>

            {code && secondsLeft > 0 ? (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-cream-subtle p-4">
                <div>
                  <p className="text-sm font-medium text-ink-muted">{t("tg.yourCode")}</p>
                  <p className="mt-0.5 font-mono text-xl font-bold" aria-label={t("tg.linkCode")}>
                    {code.code}
                  </p>
                  <p className="text-sm text-ink-muted">
                    {t("tg.worksFor", { time: `${Math.floor(secondsLeft / 60)}:${String(secondsLeft % 60).padStart(2, "0")}` })}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button variant="secondary" size="sm" onClick={copyCode}>
                    {t("tg.copy")}
                  </Button>
                  {bot && (
                    // Opening Telegram is her own action; nothing is sent by this page.
                    <a
                      href={`https://t.me/${encodeURIComponent(bot)}?start=${code.code.replace("-", "")}`}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="inline-flex h-10 items-center rounded-xl bg-emerald px-4 text-sm font-bold text-white hover:bg-emerald-strong"
                    >
                      {t("tg.openBot")}
                    </a>
                  )}
                </div>
              </div>
            ) : (
              code && <p className="text-sm text-ink-muted">{t("tg.expired")}</p>
            )}

            <div className="flex flex-wrap gap-2">
              <Button variant="primary" disabled={busy} onClick={handleNewCode}>
                {code ? t("tg.newCode") : t("tg.makeCode")}
              </Button>
              <Button variant="secondary" onClick={refresh}>
                {t("tg.checkAgain")}
              </Button>
            </div>
          </div>
        </Card>
      )}

      <Card title={t("tg.groupTitle")}>
        <p className="text-[15px] text-ink-strong">
          {t("tg.groupBody")}
        </p>
      </Card>

      {note && (
        <p role="status" className="text-sm font-medium text-emerald-strong">
          {note}
        </p>
      )}
    </div>
  );
}
