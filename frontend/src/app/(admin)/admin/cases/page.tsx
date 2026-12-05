"use client";

import { useCallback, useEffect, useState } from "react";
import { AdminOrgBar } from "@/components/admin/AdminOrgBar";
import { useAdminOrg } from "@/components/admin/AdminOrgContext";
import { SeverityBadge } from "@/components/detector";
import { Badge, Button, Card } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import {
  addOrgCaseNote,
  aiDraftReport,
  aiSuggestActions,
  aiSummarizeCase,
  aiTranslateText,
  aiTriageCase,
  downloadOrgItemBlob,
  getOrgCase,
  getOrgCaseThread,
  listOrgCaseNotes,
  listOrgInbox,
  listOrgReferrals,
  postOrgCaseThread,
  referOrgCase,
  updateOrgCaseStatus,
  updateOrgCaseTriage,
} from "@/lib/api";
import { asSeverity } from "@/lib/api/narrow";
import { openSharedBytes, openThreadMessage, sealThreadMessage } from "@/lib/crypto";
import type {
  AdminCaseOut,
  InboxEntry,
  NoteOut,
  ReferralServiceOut,
  ThreadOut,
} from "@/types";

export default function AdminCasesPage() {
  const { orgId, memberKeys } = useAdminOrg();
  const { t } = useLocale();
  const statusLabel = (s: string) => {
    const v = t(`adm.status.${s}`);
    return v === `adm.status.${s}` ? s : v;
  };
  const [inbox, setInbox] = useState<InboxEntry[]>([]);
  const [activeCase, setActiveCase] = useState<AdminCaseOut | null>(null);
  const [notes, setNotes] = useState<NoteOut[]>([]);
  const [decodedNotes, setDecodedNotes] = useState<Record<string, string>>({});
  const [newNote, setNewNote] = useState("");
  const [thread, setThread] = useState<ThreadOut | null>(null);
  const [decodedMsgs, setDecodedMsgs] = useState<Record<string, string>>({});
  const [replyText, setReplyText] = useState("");
  const [decryptedItems, setDecryptedItems] = useState<Record<string, string>>({});
  const [referrals, setReferrals] = useState<ReferralServiceOut[]>([]);
  const [referralId, setReferralId] = useState("");
  const [aiOutput, setAiOutput] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadInbox = useCallback(async () => {
    if (!orgId.trim()) return;
    setError(null);
    try {
      const [rows, refs] = await Promise.all([
        listOrgInbox(orgId.trim()),
        listOrgReferrals(orgId.trim()).catch(() => []),
      ]);
      setInbox(rows);
      setReferrals(refs);
      if (refs.length > 0) setReferralId(refs[0].id);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.inboxFailed"));
    }
  }, [orgId, t]);

  useEffect(() => {
    let active = true;
    Promise.resolve().then(() => {
      if (active) void loadInbox();
    });
    return () => {
      active = false;
    };
  }, [loadInbox]);

  async function openCase(caseId: string) {
    if (!orgId.trim()) return;
    setBusy(true);
    setError(null);
    setAiOutput(null);
    setDecryptedItems({});
    try {
      const [c, n, th] = await Promise.all([
        getOrgCase(orgId.trim(), caseId),
        listOrgCaseNotes(orgId.trim(), caseId),
        getOrgCaseThread(orgId.trim(), caseId).catch(() => null),
      ]);
      setActiveCase(c);
      setNotes(n);
      setThread(th);
      if (memberKeys) {
        const nextNotes: Record<string, string> = {};
        for (const note of n) {
          if (!note.wrapped_key) continue;
          try {
            nextNotes[note.id] = await openThreadMessage(
              note.body_ct,
              note.wrapped_key,
              memberKeys.publicKey,
              memberKeys.privateKey,
            );
          } catch {
            nextNotes[note.id] = t("adm.encryptedNote");
          }
        }
        setDecodedNotes(nextNotes);
      }
      if (th && memberKeys) {
        const next: Record<string, string> = {};
        for (const m of th.messages) {
          if (!m.wrapped_key) continue;
          try {
            next[m.id] = await openThreadMessage(
              m.body_ct,
              m.wrapped_key,
              memberKeys.publicKey,
              memberKeys.privateKey,
            );
          } catch {
            next[m.id] = t("adm.keyMismatch");
          }
        }
        setDecodedMsgs(next);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.openCaseFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDecryptItem(itemId: string, wrappedKey: string | null | undefined, mime: string) {
    if (!orgId.trim() || !activeCase || !memberKeys || !wrappedKey) return;
    setBusy(true);
    setError(null);
    try {
      const blob = await downloadOrgItemBlob(orgId.trim(), activeCase.id, itemId);
      const plain = await openSharedBytes(
        blob,
        wrappedKey,
        memberKeys.publicKey,
        memberKeys.privateKey,
      );
      const text = mime.startsWith("text/")
        ? new TextDecoder().decode(plain)
        : t("adm.decryptedBytes", { mime, n: plain.byteLength });
      setDecryptedItems((prev) => ({ ...prev, [itemId]: text }));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.decryptFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleStatus(status: "received" | "in_progress" | "resolved") {
    if (!orgId.trim() || !activeCase) return;
    setBusy(true);
    try {
      const updated = await updateOrgCaseStatus(orgId.trim(), activeCase.id, { status });
      setActiveCase(updated);
      await loadInbox();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.statusFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleTriage(severity: "critical" | "high" | "medium" | "low") {
    if (!orgId.trim() || !activeCase) return;
    setBusy(true);
    const riskBand =
      severity === "critical"
        ? "critical"
        : severity === "high"
          ? "high"
          : severity === "medium"
            ? "elevated"
            : "low";
    try {
      const updated = await updateOrgCaseTriage(orgId.trim(), activeCase.id, {
        severity,
        risk_band: riskBand,
      });
      setActiveCase(updated);
      await loadInbox();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.triageFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleAddNote(e: React.FormEvent) {
    e.preventDefault();
    if (!orgId.trim() || !activeCase || !newNote.trim() || !memberKeys) return;
    setBusy(true);
    try {
      const { bodyCtB64u, wrappedKeys } = await sealThreadMessage(newNote.trim(), {
        me: memberKeys.publicKeyB64u,
      });
      const created = await addOrgCaseNote(orgId.trim(), activeCase.id, {
        body_ct: bodyCtB64u,
        wrapped_keys: wrappedKeys,
      });
      setNotes((prev) => [...prev, created]);
      setDecodedNotes((prev) => ({ ...prev, [created.id]: newNote.trim() }));
      setNewNote("");
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.noteFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSendReply(e: React.FormEvent) {
    e.preventDefault();
    if (!orgId.trim() || !activeCase || !thread || !replyText.trim()) return;
    setBusy(true);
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
      await postOrgCaseThread(orgId.trim(), activeCase.id, {
        body_ct: bodyCtB64u,
        wrapped_keys: wrappedKeys,
      });
      setReplyText("");
      await openCase(activeCase.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.replyFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleRefer() {
    if (!orgId.trim() || !activeCase || !referralId) return;
    setBusy(true);
    try {
      await referOrgCase(orgId.trim(), activeCase.id, { referral_id: referralId });
      await openCase(activeCase.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.referFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleAi(kind: "triage" | "summarize" | "actions" | "report" | "translate") {
    if (!orgId.trim() || !activeCase) return;
    setBusy(true);
    setError(null);
    try {
      if (kind === "triage") {
        const res = await aiTriageCase(orgId.trim(), {
          items: activeCase.items.map((i) => ({
            category: i.category ?? "other",
            severity: i.severity ?? "medium",
            reason_codes: i.reason_codes,
            captured_at: i.captured_at ?? undefined,
          })),
        });
        setAiOutput(JSON.stringify(res, null, 2));
      } else if (kind === "summarize") {
        const texts = Object.values(decryptedItems);
        const res = await aiSummarizeCase(orgId.trim(), {
          texts: texts.length > 0 ? texts : [activeCase.case_code],
          lang: "en",
        });
        setAiOutput(JSON.stringify(res, null, 2));
      } else if (kind === "actions") {
        const res = await aiSuggestActions(orgId.trim(), {
          category: activeCase.items[0]?.category ?? "other",
          severity: activeCase.severity ?? "medium",
          allow_referral: activeCase.allow_referral,
          lang: "en",
        });
        setAiOutput(JSON.stringify(res, null, 2));
      } else if (kind === "report") {
        const res = await aiDraftReport(orgId.trim(), {
          case_code: activeCase.case_code,
          summary: Object.values(decryptedItems).join("\n") || activeCase.case_code,
          lang: "en",
        });
        setAiOutput(JSON.stringify(res, null, 2));
      } else {
        const res = await aiTranslateText(orgId.trim(), {
          text: Object.values(decryptedItems)[0] ?? activeCase.case_code,
          target_lang: "am",
        });
        setAiOutput(JSON.stringify(res, null, 2));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.aiUnavailable"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("adm.casesTitle")}
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">
          {t("adm.casesSubtitle")}
        </p>
      </div>

      <AdminOrgBar />

      {error && (
        <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft px-4 py-3 text-sm text-danger">
          {error}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="space-y-3">
          <h2 className="text-base font-semibold text-ink-strong">
            {t("adm.inboxCount", { n: inbox.length })}
          </h2>
          {inbox.length === 0 ? (
            <p className="text-sm text-ink-muted">{t("adm.noCases")}</p>
          ) : (
            <ul className="space-y-2">
              {inbox.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    onClick={() => void openCase(c.id)}
                    className={`w-full cursor-pointer rounded-xl border p-3 text-left ${
                      activeCase?.id === c.id
                        ? "border-emerald bg-emerald-soft/60"
                        : "border-line bg-cream-light"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-sm font-bold text-ink-strong">
                        {c.case_code}
                      </span>
                      <SeverityBadge severity={asSeverity(c.severity ?? "medium")} />
                    </div>
                    <p className="mt-1 text-xs text-ink-muted">
                      {statusLabel(c.status)} · {c.mode} · {c.risk_band ?? "—"}
                    </p>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <div className="space-y-4 lg:col-span-2">
          {!activeCase ? (
            <Card>
              <p className="text-sm text-ink-muted">{t("adm.selectCase")}</p>
            </Card>
          ) : (
            <>
              <Card className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-mono text-lg font-bold text-ink-strong">
                      {activeCase.case_code}
                    </h2>
                    <Badge tone="emerald">{activeCase.mode}</Badge>
                    <Badge tone="cream">{statusLabel(activeCase.status)}</Badge>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {(["received", "in_progress", "resolved"] as const).map((st) => (
                      <Button
                        key={st}
                        type="button"
                        variant={activeCase.status === st ? "primary" : "secondary"}
                        size="sm"
                        disabled={busy}
                        onClick={() => void handleStatus(st)}
                      >
                        {statusLabel(st)}
                      </Button>
                    ))}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold text-ink-muted">{t("adm.triage")}</span>
                  {(["critical", "high", "medium", "low"] as const).map((sev) => (
                    <Button
                      key={sev}
                      type="button"
                      variant={activeCase.severity === sev ? "primary" : "secondary"}
                      size="sm"
                      disabled={busy}
                      onClick={() => void handleTriage(sev)}
                    >
                      {t(`det.sev.${sev}`)}
                    </Button>
                  ))}
                </div>

                <div className="space-y-2">
                  <h3 className="text-sm font-semibold text-ink-strong">
                    {t("adm.sharedItems", { n: activeCase.items.length })}
                  </h3>
                  {activeCase.items.map((it) => (
                    <div
                      key={it.id}
                      className="space-y-2 rounded-xl border border-line bg-cream-light p-3"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-ink-strong">
                          {it.kind} · {it.category} · {it.severity} · {it.mime}
                        </span>
                        <Button
                          type="button"
                          variant="secondary"
                          size="sm"
                          disabled={busy || !memberKeys || !it.wrapped_key}
                          onClick={() =>
                            void handleDecryptItem(
                              it.id,
                              it.wrapped_key,
                              it.mime ?? "application/octet-stream",
                            )
                          }
                        >
                          {t("adm.decrypt")}
                        </Button>
                      </div>
                      {decryptedItems[it.id] && (
                        <p className="rounded-lg bg-white p-2.5 text-xs text-ink-strong">
                          {decryptedItems[it.id]}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              </Card>

              <Card className="space-y-3">
                <h3 className="text-sm font-semibold text-ink-strong">{t("adm.aiPanel")}</h3>
                <div className="flex flex-wrap gap-2">
                  <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={() => void handleAi("triage")}>
                    {t("adm.aiTriage")}
                  </Button>
                  <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={() => void handleAi("summarize")}>
                    {t("adm.summarize")}
                  </Button>
                  <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={() => void handleAi("actions")}>
                    {t("adm.suggestActions")}
                  </Button>
                  <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={() => void handleAi("report")}>
                    {t("adm.draftReport")}
                  </Button>
                  <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={() => void handleAi("translate")}>
                    {t("adm.translateAm")}
                  </Button>
                </div>
                {aiOutput && (
                  <pre className="max-h-48 overflow-auto rounded-xl bg-cream-light p-3 text-xs text-ink-strong">
                    {aiOutput}
                  </pre>
                )}
              </Card>

              <div className="grid gap-4 sm:grid-cols-2">
                <Card className="space-y-3">
                  <h3 className="text-sm font-semibold text-ink-strong">{t("adm.internalNotes")}</h3>
                  <ul className="space-y-1.5 text-xs">
                    {notes.map((n) => (
                      <li key={n.id} className="rounded-lg bg-cream-light p-2 text-ink-strong">
                        {decodedNotes[n.id] ?? t("adm.encryptedNote")}
                      </li>
                    ))}
                  </ul>
                  <form onSubmit={handleAddNote} className="flex gap-2">
                    <input
                      value={newNote}
                      onChange={(e) => setNewNote(e.target.value)}
                      placeholder={t("adm.notePlaceholder")}
                      className="h-10 flex-1 rounded-xl border border-line-strong bg-white px-3 text-xs"
                    />
                    <Button type="submit" variant="primary" size="sm" disabled={busy || !newNote.trim()}>
                      {t("adm.save")}
                    </Button>
                  </form>
                </Card>

                <Card className="space-y-3">
                  <h3 className="text-sm font-semibold text-ink-strong">{t("adm.referCase")}</h3>
                  <div className="flex gap-2">
                    <select
                      value={referralId}
                      onChange={(e) => setReferralId(e.target.value)}
                      className="h-10 flex-1 rounded-xl border border-line-strong bg-white px-2 text-xs"
                    >
                      {referrals.map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.name} ({r.kind})
                        </option>
                      ))}
                    </select>
                    <Button
                      type="button"
                      variant="primary"
                      size="sm"
                      disabled={busy || !activeCase.allow_referral || !referralId}
                      onClick={() => void handleRefer()}
                    >
                      {t("adm.refer")}
                    </Button>
                  </div>
                </Card>
              </div>

              {thread && (
                <Card className="space-y-3">
                  <h3 className="text-sm font-semibold text-ink-strong">{t("adm.thread")}</h3>
                  <div className="max-h-48 space-y-2 overflow-y-auto">
                    {thread.messages.map((m) => (
                      <div key={m.id} className="rounded-xl bg-cream-light p-2.5 text-xs">
                        <p className="font-semibold text-ink-strong">{m.sender}</p>
                        <p className="text-ink-strong">{decodedMsgs[m.id] ?? t("adm.encrypted")}</p>
                      </div>
                    ))}
                  </div>
                  <form onSubmit={handleSendReply} className="flex gap-2">
                    <input
                      value={replyText}
                      onChange={(e) => setReplyText(e.target.value)}
                      placeholder={t("adm.replyPlaceholder")}
                      className="h-11 flex-1 rounded-xl border border-line-strong bg-white px-3 text-sm"
                    />
                    <Button type="submit" variant="primary" size="sm" disabled={busy || !replyText.trim()}>
                      {t("adm.send")}
                    </Button>
                  </form>
                </Card>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
