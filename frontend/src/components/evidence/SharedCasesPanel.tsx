"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import {
  getShare,
  getShareThread,
  listShares,
  postShareThreadMessage,
  withdrawShare,
} from "@/lib/api";
import {
  fromB64u,
  openThreadMessage,
  sealThreadMessage,
  unwrapThreadPrivateKey,
  type UnlockedVaultKeys,
} from "@/lib/crypto";
import type { ShareOut, ThreadOut } from "@/types";

export function SharedCasesPanel({
  keys,
  refreshKey,
}: {
  keys: UnlockedVaultKeys;
  refreshKey?: number;
}) {
  const { t } = useLocale();
  const [shares, setShares] = useState<ShareOut[]>([]);
  const [activeShareId, setActiveShareId] = useState<string | null>(null);
  const [thread, setThread] = useState<ThreadOut | null>(null);
  const [decodedMessages, setDecodedMessages] = useState<Record<string, string>>({});
  const [replyText, setReplyText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const rows = await listShares();
      setShares(rows);
    } catch {
      // Unreachable or unauthenticated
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
  }, [load, refreshKey]);

  async function handleWithdraw(shareId: string) {
    setBusy(true);
    setError(null);
    try {
      await withdrawShare(shareId);
      if (activeShareId === shareId) {
        setActiveShareId(null);
        setThread(null);
      }
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("share.withdrawError"));
    } finally {
      setBusy(false);
    }
  }

  async function handleOpenThread(shareId: string) {
    setBusy(true);
    setError(null);
    try {
      const [detail, th] = await Promise.all([getShare(shareId), getShareThread(shareId)]);
      setActiveShareId(shareId);
      setThread(th);
      if (detail.thread_key_wrapped && detail.thread_public_key) {
        const threadSk = await unwrapThreadPrivateKey(
          detail.thread_key_wrapped,
          keys.publicKey,
          keys.privateKey,
        );
        const threadPk = await fromB64u(detail.thread_public_key);
        const next: Record<string, string> = {};
        for (const m of th.messages) {
          if (!m.wrapped_key) continue;
          try {
            next[m.id] = await openThreadMessage(m.body_ct, m.wrapped_key, threadPk, threadSk);
          } catch {
            next[m.id] = "[Could not decrypt message]";
          }
        }
        setDecodedMessages(next);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t("share.threadError"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSendReply(e: React.FormEvent) {
    e.preventDefault();
    if (!activeShareId || !thread || !replyText.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const recipientKeys: Record<string, string> = {
        survivor: thread.thread_public_key,
      };
      for (const r of thread.recipients) {
        recipientKeys[r.member_id] = r.public_key;
      }
      const { bodyCtB64u, wrappedKeys } = await sealThreadMessage(
        replyText.trim(),
        recipientKeys,
      );
      await postShareThreadMessage(activeShareId, {
        body_ct: bodyCtB64u,
        wrapped_keys: wrappedKeys,
      });
      setReplyText("");
      await handleOpenThread(activeShareId);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("share.sendError"));
    } finally {
      setBusy(false);
    }
  }

  if (shares.length === 0) return null;

  return (
    <Card className="space-y-4">
      <h2 className="text-base font-semibold text-ink-strong">{t("share.sharedListTitle")}</h2>
      {error && (
        <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-sm text-danger">
          {error}
        </div>
      )}
      <ul className="space-y-2">
        {shares.map((s) => (
          <li
            key={s.id}
            className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-cream-light px-3.5 py-2.5"
          >
            <div className="space-y-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-ink-strong">{s.org.name}</span>
                <Badge tone="emerald">{s.case_code}</Badge>
                <Badge tone={s.status === "withdrawn" ? "danger" : "cream"}>{s.status}</Badge>
              </div>
              <p className="text-xs text-ink-muted">
                {s.mode} · {new Date(s.shared_at).toLocaleDateString()}
              </p>
            </div>
            {s.status !== "withdrawn" && (
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={busy}
                  onClick={() => void handleOpenThread(s.id)}
                >
                  {t("share.openThread")}
                </Button>
                <Button
                  type="button"
                  variant="danger"
                  size="sm"
                  disabled={busy}
                  onClick={() => void handleWithdraw(s.id)}
                >
                  {t("share.withdrawBtn")}
                </Button>
              </div>
            )}
          </li>
        ))}
      </ul>

      {thread && activeShareId && (
        <div className="space-y-3 rounded-2xl border border-line bg-white p-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-ink-strong">
              {t("share.threadTitle", { code: thread.case_code })}
            </h3>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => {
                setThread(null);
                setActiveShareId(null);
              }}
            >
              {t("packs.done")}
            </Button>
          </div>
          <div className="max-h-52 space-y-2 overflow-y-auto">
            {thread.messages.map((m) => (
              <div
                key={m.id}
                className="rounded-xl border border-line bg-cream-light px-3 py-2 text-xs"
              >
                <p className="font-semibold text-ink-strong">
                  {m.sender} · {new Date(m.sent_at).toLocaleString()}
                </p>
                <p className="mt-1 text-ink-strong">
                  {decodedMessages[m.id] ?? "[Encrypted]"}
                </p>
              </div>
            ))}
          </div>
          <form onSubmit={handleSendReply} className="flex gap-2">
            <input
              value={replyText}
              onChange={(e) => setReplyText(e.target.value)}
              placeholder={t("share.replyPlaceholder")}
              className="h-11 flex-1 rounded-xl border border-line-strong bg-cream-light px-3 text-sm"
            />
            <Button type="submit" variant="primary" size="sm" disabled={busy || !replyText.trim()}>
              {t("share.sendBtn")}
            </Button>
          </form>
        </div>
      )}
    </Card>
  );
}
