"use client";

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Badge, Button, Card } from "@/components/ui";
import { useAuth } from "@/hooks/useAuth";
import { useLocale } from "@/hooks/useLocale";
import {
  createCase,
  uploadEncryptedItem,
} from "@/lib/api";
import {
  encryptCaseTitle,
  getUnlockedVaultKeys,
  sealVaultItem,
} from "@/lib/crypto";
import {
  forgetShareIdInUrl,
  takeSharedPayload,
} from "@/lib/pwa/shareHandoff";
import type { SharedPayload } from "@/lib/pwa/shareStore";
import { listOwnCases } from "@/lib/vault/ownCases";
import type { CaseOut } from "@/types";

function ShareTargetContent() {
  const params = useSearchParams();
  const sid = params.get("sid");
  const shareError = params.get("share_error");

  const { session } = useAuth();
  const { t } = useLocale();
  const [payload, setPayload] = useState<SharedPayload | null>(null);
  // True once a share id (or share_error) arrived but no payload could be taken. Kept in state
  // because removing the id from the URL updates `sid` to null right after the lookup.
  const [expired, setExpired] = useState(false);
  const [cases, setCases] = useState<CaseOut[]>([]);
  const [caseTitles, setCaseTitles] = useState<Record<string, string>>({});
  const [targetCase, setTargetCase] = useState("NEW");
  const [saving, setSaving] = useState(false);
  const [savedNote, setSavedNote] = useState<string | null>(null);

  // The shared content is handed over by the service worker (never via the URL), then the
  // one-time id is removed from the address bar. Runs only when an id is present, so the
  // re-render after the id is removed never clears the payload.
  useEffect(() => {
    if (!sid && !shareError) return;
    let active = true;
    takeSharedPayload(sid)
      .then((taken) => {
        if (!active) return;
        if (taken) setPayload(taken);
        else setExpired(true);
      })
      .catch(() => {
        if (active) setExpired(true);
      })
      .finally(() => forgetShareIdInUrl());
    return () => {
      active = false;
    };
  }, [sid, shareError]);

  const { title = "", text = "", url = "" } = payload ?? {};
  const images = (payload?.files ?? []).filter((f) => f.type.startsWith("image/"));
  const hasPayload = Boolean(title || text || url || images.length > 0);

  useEffect(() => {
    const keys = getUnlockedVaultKeys(session?.userId);
    if (!keys) return;
    // Only cases of the vault the open PIN unlocked (FR-SAF-4).
    listOwnCases(keys)
      .then((own) => {
        setCases(own.map((c) => c.raw));
        setCaseTitles(Object.fromEntries(own.map((c) => [c.raw.id, c.title])));
        if (own.length > 0) setTargetCase(own[0].raw.id);
      })
      .catch(() => {
        // Offline
      });
  }, [session?.userId]);

  // iPhone has no share-sheet target for web apps (FR-SHR-7): paste or pick the screenshot here.
  // The content stays in memory until it is sealed.
  const [pasteNote, setPasteNote] = useState<string | null>(null);
  async function handlePaste() {
    setPasteNote(null);
    try {
      const clip = (await navigator.clipboard.readText()).trim();
      if (clip) setPayload({ title: "", text: clip, url: "", files: [] });
      else setPasteNote(t("inbox.nothingToPaste"));
    } catch {
      setPasteNote(t("inbox.pasteBlocked"));
    }
  }
  function handlePick(files: FileList | null) {
    const picked = Array.from(files ?? []).filter((f) => f.type.startsWith("image/"));
    if (picked.length) setPayload({ title: "", text: "", url: "", files: picked });
  }

  async function handleSaveToVault() {
    if (!hasPayload) return;
    const keys = getUnlockedVaultKeys(session?.userId);
    if (!keys) {
      setSavedNote(t("inbox.unlockFirst"));
      return;
    }
    setSaving(true);
    setSavedNote(null);
    try {
      let caseId = targetCase;
      if (caseId === "NEW") {
        const titleCt = await encryptCaseTitle(title || t("inbox.defaultTitle"), keys);
        const created = await createCase({ title_ct: titleCt });
        caseId = created.id;
      }
      let saved = 0;
      const combined = [title, text, url].filter(Boolean).join("\n");
      if (combined) {
        const sealed = await sealVaultItem({
          caseId,
          keys,
          content: combined,
          mime: "text/plain",
          source: "share",
          category: "other",
          severity: "medium",
        });
        await uploadEncryptedItem(caseId, sealed);
        saved += 1;
      }
      for (const image of images) {
        const sealed = await sealVaultItem({
          caseId,
          keys,
          content: new Uint8Array(await image.arrayBuffer()),
          mime: image.type,
          source: "share",
          category: "other",
          severity: "medium",
        });
        await uploadEncryptedItem(caseId, sealed);
        saved += 1;
      }
      setPayload(null);
      setSavedNote(t("inbox.saved", { n: saved, code: caseId.slice(0, 8) }));
    } catch (err) {
      setSavedNote(err instanceof Error ? err.message : t("inbox.saveFailed"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold text-ink-strong">{t("inbox.incoming")}</h2>
        <Badge tone={hasPayload ? "emerald" : "cream"}>
          {hasPayload ? t("inbox.captured") : t("inbox.waiting")}
        </Badge>
      </div>

      {hasPayload ? (
        <div className="space-y-2 rounded-xl border border-line bg-cream-subtle p-4 text-sm text-ink-strong">
          {title && (
            <p>
              <span className="font-semibold">{t("inbox.title")}</span> {title}
            </p>
          )}
          {text && (
            <p>
              <span className="font-semibold">{t("inbox.text")}</span> {text}
            </p>
          )}
          {url && (
            <p className="break-all">
              <span className="font-semibold">{t("inbox.link")}</span> {url}
            </p>
          )}
          {images.length > 0 && (
            <p>
              <span className="font-semibold">{t("inbox.images")}</span> {images.length}
            </p>
          )}
        </div>
      ) : expired ? (
        <p className="rounded-xl border border-dashed border-line-strong bg-cream-subtle p-5 text-sm text-ink-muted">
          {t("inbox.expired")}
        </p>
      ) : (
        <div className="space-y-3 rounded-xl border border-dashed border-line-strong bg-cream-subtle p-5 text-sm text-ink-muted">
          <p>{t("inbox.howTo")}</p>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="secondary" size="sm" onClick={handlePaste}>
              {t("ev.paste")}
            </Button>
            <label className="inline-flex h-10 cursor-pointer items-center rounded-xl border border-line-strong bg-white px-4 text-sm font-semibold text-ink-strong focus-within:ring-2 focus-within:ring-emerald/30">
              {t("inbox.chooseScreenshot")}
              <input
                type="file"
                accept="image/*"
                multiple
                className="sr-only"
                onChange={(e) => handlePick(e.target.files)}
              />
            </label>
          </div>
          <textarea
            rows={3}
            aria-label={t("inbox.typeHere")}
            placeholder={t("inbox.typeHere")}
            onBlur={(e) => {
              const v = e.target.value.trim();
              if (v) setPayload({ title: "", text: v, url: "", files: [] });
            }}
            className="w-full rounded-xl border border-line-strong bg-white p-3 text-base text-ink-strong"
          />
          {pasteNote && <p role="status">{pasteNote}</p>}
        </div>
      )}

      {savedNote && (
        <div className="rounded-xl border border-emerald/25 bg-emerald-soft px-3.5 py-2.5 text-xs font-medium text-emerald-strong">
          {savedNote}
        </div>
      )}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <select
          aria-label={t("inbox.assign")}
          value={targetCase}
          onChange={(e) => setTargetCase(e.target.value)}
          className="h-11 rounded-xl border border-line-strong bg-cream-light px-3.5 text-sm font-medium text-ink-strong"
        >
          {cases.map((c) => (
            <option key={c.id} value={c.id}>
              {t("inbox.caseOption", { title: caseTitles[c.id] ?? t("inbox.caseCode", { code: c.id.slice(0, 8) }), n: c.item_count })}
            </option>
          ))}
          <option value="NEW">{t("inbox.newCase")}</option>
        </select>
        <Button
          variant="primary"
          disabled={!hasPayload || saving}
          onClick={handleSaveToVault}
        >
          {saving ? t("inbox.saving") : t("inbox.save")}
        </Button>
      </div>
    </Card>
  );
}

export default function ShareTargetPage() {
  const { t } = useLocale();
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("dash.nav.shareInbox")}
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">{t("inbox.subtitle")}</p>
      </div>

      <div className="rounded-2xl border border-line bg-cream/45 p-4 text-xs text-ink-strong sm:text-sm">
        {t("inbox.onlySees")}
      </div>

      <Suspense fallback={<Card>{t("inbox.loading")}</Card>}>
        <ShareTargetContent />
      </Suspense>
    </div>
  );
}
