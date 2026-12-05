"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Badge, Button, Modal } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import {
  bytesToBase64,
  downloadItemBlob,
  issuePackManifest,
  listCaseItems,
  renderPackPdf,
  sha256Hex,
} from "@/lib/api";
import { unsealVaultItem, type UnlockedVaultKeys } from "@/lib/crypto";
import type { Case, ItemOut, Locale, PackManifestOut, RenderItemIn } from "@/types";

export interface ExportPackModalProps {
  open: boolean;
  caseItem: Case | null;
  keys: UnlockedVaultKeys;
  onClose: () => void;
  onExported?: (message: string) => void;
}

interface ExportResult {
  issued: PackManifestOut;
  pdfBytes: Uint8Array;
  pdfSha256: string;
}

function triggerDownload(bytes: Uint8Array | string, filename: string, mime: string): void {
  const blobPart: BlobPart =
    typeof bytes === "string"
      ? bytes
      : bytes.slice().buffer;
  const blob = new Blob([blobPart], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

const IMAGE_MIMES = new Set(["image/png", "image/jpeg", "image/webp"]);

export function ExportPackModal({
  open,
  caseItem,
  keys,
  onClose,
  onExported,
}: ExportPackModalProps) {
  const { locale, t } = useLocale();
  const [packLang, setPackLang] = useState<Locale | null>(null);
  const effectiveLang = packLang ?? locale;
  const [caseItems, setCaseItems] = useState<ItemOut[]>([]);
  const [selectedSeqs, setSelectedSeqs] = useState<Set<number>>(new Set());
  const [loadingItems, setLoadingItems] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ExportResult | null>(null);
  const [copiedCode, setCopiedCode] = useState(false);

  useEffect(() => {
    if (!open || !caseItem) return;
    let active = true;
    Promise.resolve()
      .then(() => {
        if (!active) return null;
        setLoadingItems(true);
        setError(null);
        setResult(null);
        setCopiedCode(false);
        return listCaseItems(caseItem.id);
      })
      .then((rows) => {
        if (!active || !rows) return;
        const sorted = [...rows].sort((a, b) => a.seq - b.seq);
        setCaseItems(sorted);
        setSelectedSeqs(new Set(sorted.map((r) => r.seq)));
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : t("packs.loadError"));
      })
      .finally(() => {
        if (active) setLoadingItems(false);
      });
    return () => {
      active = false;
    };
  }, [open, caseItem, t]);

  function handleClose() {
    // Drop in-memory PDF bytes and manifest from component state immediately on close.
    setResult(null);
    setError(null);
    setCopiedCode(false);
    onClose();
  }

  function toggleSeq(seq: number) {
    setSelectedSeqs((prev) => {
      const next = new Set(prev);
      if (next.has(seq)) next.delete(seq);
      else next.add(seq);
      return next;
    });
  }

  async function handleGenerate() {
    if (!caseItem) return;
    setGenerating(true);
    setError(null);
    try {
      const issued = await issuePackManifest(caseItem.id);
      const chosen = caseItems.filter((item) => selectedSeqs.has(item.seq));
      const renderedItems: RenderItemIn[] = [];

      for (const item of chosen) {
        if (!item.wrapped_item_key) continue;
        const ciphertext = await downloadItemBlob(item.id);
        const plain = await unsealVaultItem({
          caseId: caseItem.id,
          itemId: item.id,
          keys,
          wrappedItemKeyB64u: item.wrapped_item_key,
          ciphertext,
          expectedItemHash: item.item_hash,
          senderCtB64u: item.sender_ct,
        });
        if (IMAGE_MIMES.has(plain.mime)) {
          renderedItems.push({
            seq: item.seq,
            image_b64: bytesToBase64(plain.contentBytes),
            image_type: plain.mime as "image/png" | "image/jpeg" | "image/webp",
          });
        } else {
          renderedItems.push({
            seq: item.seq,
            text:
              plain.contentText ??
              `[Attachment: ${plain.mime}, ${plain.contentBytes.byteLength} bytes]`,
          });
        }
      }

      const { bytes, sha256Header } = await renderPackPdf({
        code: issued.code,
        manifest: issued.manifest,
        lang: effectiveLang,
        items: renderedItems,
      });
      const pdfSha256 = sha256Header ?? (await sha256Hex(bytes));
      triggerDownload(bytes, `zagol-pack-${issued.code}.pdf`, "application/pdf");
      setResult({ issued, pdfBytes: bytes, pdfSha256 });
      onExported?.(t("packs.exportedBanner", { code: issued.code }));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("packs.exportError"));
    } finally {
      setGenerating(false);
    }
  }

  function handleDownloadManifest() {
    if (!result) return;
    const bundle = JSON.stringify(
      {
        code: result.issued.code,
        key_id: result.issued.key_id,
        pdf_sha256: result.pdfSha256,
        manifest: result.issued.manifest,
        signature: result.issued.signature,
      },
      null,
      2,
    );
    triggerDownload(
      bundle,
      `zagol-manifest-${result.issued.code}.json`,
      "application/json",
    );
  }

  async function handleCopyCode() {
    if (!result) return;
    try {
      await navigator.clipboard.writeText(result.issued.code);
      setCopiedCode(true);
    } catch {
      setCopiedCode(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title={caseItem ? t("packs.modalTitle", { title: caseItem.title }) : t("packs.exportPdf")}
    >
      <div className="space-y-4">
        <p className="text-sm text-ink-muted">{t("packs.memoryNotice")}</p>

        {error && (
          <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-sm text-danger">
            {error}
          </div>
        )}

        {!result ? (
          <>
            <label className="block space-y-1.5 text-sm font-medium text-ink-strong">
              <span>{t("packs.languageLabel")}</span>
              <select
                value={effectiveLang}
                onChange={(e) => setPackLang(e.target.value as Locale)}
                className="h-11 w-full rounded-xl border border-line-strong bg-white px-3 text-base text-ink-strong"
              >
                <option value="en">English</option>
                <option value="am">አማርኛ (Amharic)</option>
                <option value="om">Afaan Oromoo</option>
                <option value="ti">ትግርኛ (Tigrigna)</option>
              </select>
            </label>

            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium text-ink-strong">
                  {t("packs.selectItems")}
                </span>
                {caseItems.length > 0 && (
                  <button
                    type="button"
                    onClick={() =>
                      setSelectedSeqs(
                        selectedSeqs.size === caseItems.length
                          ? new Set()
                          : new Set(caseItems.map((i) => i.seq)),
                      )
                    }
                    className="min-h-11 px-2 text-xs font-semibold text-emerald-strong hover:underline"
                  >
                    {selectedSeqs.size === caseItems.length
                      ? t("packs.deselectAll")
                      : t("packs.selectAll")}
                  </button>
                )}
              </div>

              {loadingItems ? (
                <p className="text-sm text-ink-muted">{t("packs.loadingItems")}</p>
              ) : caseItems.length === 0 ? (
                <p className="text-sm text-ink-muted">{t("packs.noItems")}</p>
              ) : (
                <ul className="max-h-56 space-y-2 overflow-y-auto rounded-xl border border-line bg-cream-light p-2.5">
                  {caseItems.map((item) => (
                    <li key={item.id}>
                      <label className="flex min-h-11 cursor-pointer items-center gap-3 rounded-lg px-2 py-1.5 hover:bg-white">
                        <input
                          type="checkbox"
                          checked={selectedSeqs.has(item.seq)}
                          onChange={() => toggleSeq(item.seq)}
                          className="h-5 w-5 accent-emerald"
                        />
                        <span className="text-sm text-ink-strong">
                          #{item.seq} · {item.category.replace(/_/g, " ")} · {item.severity} ·{" "}
                          {new Date(item.captured_at).toLocaleDateString()}
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="flex flex-wrap justify-end gap-2 pt-2">
              <Button type="button" variant="secondary" onClick={handleClose}>
                {t("packs.cancel")}
              </Button>
              <Button
                type="button"
                variant="primary"
                disabled={generating || loadingItems || selectedSeqs.size === 0}
                onClick={() => void handleGenerate()}
              >
                {generating ? t("packs.generating") : t("packs.generate")}
              </Button>
            </div>
          </>
        ) : (
          <div className="space-y-4">
            <div className="rounded-2xl border border-emerald/25 bg-emerald-soft/60 p-4 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold uppercase tracking-wide text-emerald-strong">
                  {t("packs.readyTitle")}
                </span>
                <Badge tone="emerald">{result.issued.code}</Badge>
              </div>
              <p className="text-xs text-ink-muted break-all">
                {t("packs.sha256Label")}: <code>{result.pdfSha256}</code>
              </p>
            </div>

            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="primary"
                onClick={() =>
                  triggerDownload(
                    result.pdfBytes,
                    `zagol-pack-${result.issued.code}.pdf`,
                    "application/pdf",
                  )
                }
              >
                {t("packs.downloadPdf")}
              </Button>
              <Button type="button" variant="secondary" onClick={handleDownloadManifest}>
                {t("packs.downloadManifest")}
              </Button>
              <Button type="button" variant="secondary" onClick={() => void handleCopyCode()}>
                {copiedCode ? t("packs.copied") : t("packs.copyCode")}
              </Button>
            </div>

            <div className="rounded-xl border border-line bg-cream-light p-3 text-sm">
              <p className="text-ink-muted">{t("packs.verifyHint")}</p>
              <Link
                href={`/verify/${encodeURIComponent(result.issued.code)}`}
                target="_blank"
                rel="noopener noreferrer"
                className="mt-1 inline-flex min-h-11 items-center font-semibold text-emerald-strong underline"
              >
                /verify/{result.issued.code}
              </Link>
            </div>

            <div className="flex justify-end">
              <Button type="button" variant="secondary" onClick={handleClose}>
                {t("packs.done")}
              </Button>
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
