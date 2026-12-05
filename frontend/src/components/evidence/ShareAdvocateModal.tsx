"use client";

import { useEffect, useState } from "react";
import { Badge, Button, Modal } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import {
  createShareDraft,
  downloadItemBlob,
  listCaseItems,
  listReceivingOrgs,
  previewShare,
  submitShare,
  uploadShareItemBlob,
} from "@/lib/api";
import { asSeverity } from "@/lib/api/narrow";
import {
  generateThreadKeypair,
  sealBytesForRecipients,
  unsealVaultItem,
  type UnlockedVaultKeys,
} from "@/lib/crypto";
import type {
  Case,
  ItemOut,
  OrgSummary,
  PreviewOut,
  ShareItemIn,
  ShareOut,
} from "@/types";

export interface ShareAdvocateModalProps {
  open: boolean;
  caseItem: Case | null;
  keys: UnlockedVaultKeys;
  onClose: () => void;
  onShared?: (share: ShareOut) => void;
}

export function ShareAdvocateModal({
  open,
  caseItem,
  keys,
  onClose,
  onShared,
}: ShareAdvocateModalProps) {
  const { locale, t } = useLocale();
  const [orgs, setOrgs] = useState<OrgSummary[]>([]);
  const [orgId, setOrgId] = useState("");
  const [mode, setMode] = useState<"anonymous" | "identified">("anonymous");
  const [allowReferral, setAllowReferral] = useState(false);
  const [caseItems, setCaseItems] = useState<ItemOut[]>([]);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [preview, setPreview] = useState<PreviewOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !caseItem) return;
    let active = true;
    Promise.resolve()
      .then(() => {
        if (!active) return null;
        setError(null);
        setPreview(null);
        return Promise.all([listReceivingOrgs(), listCaseItems(caseItem.id)]);
      })
      .then((res) => {
        if (!active || !res) return;
        const [orgList, items] = res;
        setOrgs(orgList);
        if (orgList.length > 0) setOrgId(orgList[0].id);
        setCaseItems(items);
        setSelectedIds(new Set(items.map((i) => i.id)));
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : t("share.loadError"));
      });
    return () => {
      active = false;
    };
  }, [open, caseItem, t]);

  async function handlePreview() {
    if (!orgId) return;
    setBusy(true);
    setError(null);
    try {
      const p = await previewShare({
        org_id: orgId,
        mode,
        items: Math.max(1, selectedIds.size),
        allow_referral: allowReferral,
        lang: locale,
      });
      setPreview(p);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("share.previewError"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmit() {
    if (!caseItem || !orgId || selectedIds.size === 0) return;
    setBusy(true);
    setError(null);
    try {
      const p =
        preview ??
        (await previewShare({
          org_id: orgId,
          mode,
          items: selectedIds.size,
          allow_referral: allowReferral,
          lang: locale,
        }));

      const recipientKeys: Record<string, string> = {};
      for (const r of p.recipients) {
        recipientKeys[r.member_id] = r.public_key;
      }

      const { threadPublicKeyB64u, threadKeyWrappedB64u } =
        await generateThreadKeypair(keys.publicKey);

      const chosen = caseItems.filter((i) => selectedIds.has(i.id) && i.wrapped_item_key);
      const itemDrafts: ShareItemIn[] = [];
      const blobsByRef = new Map<number, Uint8Array>();

      for (const item of chosen) {
        const ct = await downloadItemBlob(item.id);
        const plain = await unsealVaultItem({
          caseId: caseItem.id,
          itemId: item.id,
          keys,
          wrappedItemKeyB64u: item.wrapped_item_key!,
          ciphertext: ct,
          expectedItemHash: item.item_hash,
          senderCtB64u: item.sender_ct,
        });
        const { ciphertext, wrappedKeys } = await sealBytesForRecipients(
          plain.contentBytes,
          recipientKeys,
        );
        const ref = item.seq;
        blobsByRef.set(ref, ciphertext);
        itemDrafts.push({
          ref,
          kind: "evidence",
          size_bytes: ciphertext.byteLength,
          mime: plain.mime,
          wrapped_keys: wrappedKeys,
          captured_at: item.captured_at,
          category: item.category,
          severity: asSeverity(item.severity),
          reason_codes: [],
          item_hash: item.item_hash,
        });
      }

      const draft = await createShareDraft({
        org_id: orgId,
        case_id: caseItem.id,
        mode,
        allow_referral: allowReferral,
        consent: true,
        thread_public_key: threadPublicKeyB64u,
        thread_key_wrapped: threadKeyWrappedB64u,
        items: itemDrafts,
      });

      for (const di of draft.items) {
        const blob = blobsByRef.get(di.ref);
        if (blob) {
          await uploadShareItemBlob(draft.id, di.id, blob);
        }
      }

      const submitted = await submitShare(draft.id);
      onShared?.(submitted);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("share.submitError"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={caseItem ? t("share.modalTitle", { title: caseItem.title }) : t("share.title")}
    >
      <div className="space-y-4">
        {error && (
          <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-sm text-danger">
            {error}
          </div>
        )}

        <label className="block space-y-1 text-sm font-medium text-ink-strong">
          <span>{t("share.orgLabel")}</span>
          <select
            value={orgId}
            onChange={(e) => {
              setOrgId(e.target.value);
              setPreview(null);
            }}
            className="h-11 w-full rounded-xl border border-line-strong bg-white px-3 text-base"
          >
            {orgs.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </label>

        <div className="grid gap-3 sm:grid-cols-2">
          <button
            type="button"
            onClick={() => {
              setMode("anonymous");
              setPreview(null);
            }}
            className={`min-h-14 cursor-pointer rounded-2xl border p-3.5 text-left ${
              mode === "anonymous"
                ? "border-emerald bg-emerald-soft/60"
                : "border-line bg-cream-light"
            }`}
          >
            <p className="text-sm font-semibold text-ink-strong">{t("share.anonymous")}</p>
            <Badge tone="emerald">{t("share.anonymousBadge")}</Badge>
          </button>
          <button
            type="button"
            onClick={() => {
              setMode("identified");
              setPreview(null);
            }}
            className={`min-h-14 cursor-pointer rounded-2xl border p-3.5 text-left ${
              mode === "identified"
                ? "border-pink bg-pink-soft/60"
                : "border-line bg-cream-light"
            }`}
          >
            <p className="text-sm font-semibold text-ink-strong">{t("share.identified")}</p>
            <Badge tone="pink">{t("share.identifiedBadge")}</Badge>
          </button>
        </div>

        <label className="flex min-h-11 cursor-pointer items-center gap-2.5 text-sm text-ink-strong">
          <input
            type="checkbox"
            checked={allowReferral}
            onChange={(e) => {
              setAllowReferral(e.target.checked);
              setPreview(null);
            }}
            className="h-5 w-5 accent-emerald"
          />
          {t("share.allowReferral")}
        </label>

        {caseItems.length > 0 && (
          <div className="space-y-1.5">
            <p className="text-sm font-medium text-ink-strong">{t("share.selectItems")}</p>
            <ul className="max-h-40 space-y-1.5 overflow-y-auto rounded-xl border border-line bg-cream-light p-2.5">
              {caseItems.map((it) => (
                <li key={it.id}>
                  <label className="flex min-h-10 cursor-pointer items-center gap-2 text-xs text-ink-strong">
                    <input
                      type="checkbox"
                      checked={selectedIds.has(it.id)}
                      onChange={() =>
                        setSelectedIds((prev) => {
                          const next = new Set(prev);
                          if (next.has(it.id)) next.delete(it.id);
                          else next.add(it.id);
                          return next;
                        })
                      }
                      className="h-4 w-4 accent-emerald"
                    />
                    #{it.seq} · {it.category} · {it.severity}
                  </label>
                </li>
              ))}
            </ul>
          </div>
        )}

        {preview && (
          <div className="space-y-2 rounded-xl border border-emerald/30 bg-emerald-soft/40 p-3.5 text-xs text-ink-strong">
            <p className="font-semibold text-emerald-strong">
              {t("share.previewTitle", { count: preview.recipients.length })}
            </p>
            <ul className="list-disc space-y-1 pl-4">
              {preview.lines.map((line, i) => (
                <li key={i}>{line}</li>
              ))}
            </ul>
          </div>
        )}

        <div className="flex flex-wrap justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t("packs.cancel")}
          </Button>
          <Button
            type="button"
            variant="secondary"
            disabled={busy || !orgId}
            onClick={() => void handlePreview()}
          >
            {t("share.previewBtn")}
          </Button>
          <Button
            type="button"
            variant="primary"
            disabled={busy || !orgId || selectedIds.size === 0}
            onClick={() => void handleSubmit()}
          >
            {busy ? t("share.submitting") : t("share.submitBtn")}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
