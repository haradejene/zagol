"use client";

import { useState } from "react";
import type { Evidence } from "@/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { useLocale } from "@/hooks/useLocale";

/** Shows a decrypted screenshot from memory; the object URL is revoked as soon as it is drawn. */
function MemoryImage({ blob, alt }: { blob: Blob; alt: string }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element -- in-memory blob, never a remote image
    <img
      alt={alt}
      className="mt-2.5 max-h-96 w-auto rounded-lg border border-line/50"
      ref={(el) => {
        if (!el) return;
        const url = URL.createObjectURL(blob);
        el.src = url;
        el.onload = () => URL.revokeObjectURL(url);
        return () => URL.revokeObjectURL(url);
      }}
    />
  );
}

export function BlurredItem({
  item,
  onRevealDecrypt,
  onReadForMe,
  onDelete,
}: {
  item: Evidence;
  onRevealDecrypt?: (item: Evidence) => Promise<void>;
  /** Decrypts in memory and returns a neutral summary; the message itself stays hidden. */
  onReadForMe?: (item: Evidence) => Promise<string[] | null>;
  onDelete?: (itemId: string) => Promise<void>;
}) {
  const [revealed, setRevealed] = useState(!item.isSensitive);
  const [busy, setBusy] = useState(false);
  const { t } = useLocale();
  const [summary, setSummary] = useState<string[] | null>(null);
  const [summaryNote, setSummaryNote] = useState<string | null>(null);
  const isText = !item.mime || item.mime.startsWith("text/");

  async function handleToggleReveal() {
    const next = !revealed;
    if (next && !item.decryptedContent && !item.decryptedImage && onRevealDecrypt) {
      setBusy(true);
      try {
        await onRevealDecrypt(item);
      } finally {
        setBusy(false);
      }
    }
    setRevealed(next);
  }

  async function handleReadForMe() {
    if (!onReadForMe) return;
    if (summary) {
      setSummary(null);
      return;
    }
    setBusy(true);
    setSummaryNote(null);
    try {
      const out = await onReadForMe(item);
      if (out) setSummary(out);
      else setSummaryNote(t("ev.item.readFailed"));
    } catch {
      setSummaryNote(t("ev.item.openFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rounded-2xl border border-line bg-white p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-sm font-semibold text-ink-strong">
            {item.seq ? `#${item.seq} · ` : ""}
            {item.title.startsWith("ev.cat.")
              ? t("ev.item.title", { cat: t(`ev.catName.${item.title.slice(7)}`) })
              : item.title}
          </p>
          <p className="mt-0.5 text-xs text-ink-muted">
            {t(`ev.item.type.${item.type}`)} · {item.sourcePlatform ?? "app"} ·{" "}
            {new Date(item.capturedAt).toLocaleString()}
            {item.severity ? ` · ${t(`ev.sev.${item.severity}`)}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {item.isSensitive && <Badge tone="pink">{t("ev.item.hidden")}</Badge>}
          {onReadForMe && isText && (
            <Button variant="secondary" size="sm" disabled={busy} onClick={handleReadForMe}>
              {summary ? t("ev.item.closeSummary") : t("ev.item.readForMe")}
            </Button>
          )}
          <Button
            variant="secondary"
            size="sm"
            disabled={busy}
            onClick={handleToggleReveal}
          >
            {busy ? t("ev.item.decrypting") : revealed ? t("ev.item.hide") : t("ev.item.tapToView")}
          </Button>
          {onDelete && (
            <Button
              variant="danger"
              size="sm"
              disabled={busy}
              onClick={() => onDelete(item.id)}
            >
              {t("ev.item.delete")}
            </Button>
          )}
        </div>
      </div>

      {(summary || summaryNote) && (
        <div role="status" className="mt-3 space-y-1.5 rounded-xl border border-emerald/25 bg-emerald-soft/50 p-3.5 text-[15px] text-ink-strong">
          {summaryNote && <p>{summaryNote}</p>}
          {summary?.map((line, i) => (
            <p key={i} className={i === 0 ? "font-semibold" : undefined}>
              {line}
            </p>
          ))}
        </div>
      )}

      <div
        className={`mt-3 rounded-xl border border-line/60 bg-cream-light p-3.5 text-xs transition-all ${
          revealed ? "blur-none select-text" : "blur-md select-none"
        }`}
        aria-hidden={!revealed}
      >
        <p className="font-mono text-ink-strong break-all">
          {t("ev.item.itemHash")} {item.itemHash ?? item.sha256}
        </p>
        {item.chainHash && (
          <p className="mt-1 font-mono text-ink-muted break-all">
            {t("ev.item.chainHash")} {item.chainHash}
          </p>
        )}
        {item.perceptualHash && (
          <p className="mt-1 font-mono text-ink-muted">
            dHash: {item.perceptualHash}
          </p>
        )}
        {item.decryptedSender && (
          <p className="mt-1 text-ink-strong">
            <span className="font-semibold">{t("ev.item.sender")}</span>{" "}
            {item.decryptedSender}
          </p>
        )}
        {item.decryptedContent && (
          <p className="mt-2.5 whitespace-pre-wrap rounded-lg border border-line/50 bg-white p-2.5 text-ink">
            {item.decryptedContent}
          </p>
        )}
        {revealed && item.decryptedImage && <MemoryImage blob={item.decryptedImage} alt={t("ev.item.screenshotAlt")} />}
        {item.notes && !item.decryptedContent && (
          <p className="mt-2.5 rounded-lg border border-line/50 bg-white p-2.5 text-ink">
            <span className="font-semibold">{t("ev.item.note")}</span> {item.notes}
          </p>
        )}
      </div>
    </div>
  );
}
