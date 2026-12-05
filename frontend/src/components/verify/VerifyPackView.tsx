"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Input } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import {
  ApiError,
  sha256Hex,
  verifyPackByCode,
  verifyPackManifest,
} from "@/lib/api";
import type { VerifyOut } from "@/types";

export interface VerifyPackViewProps {
  initialCode?: string;
}

function parseManifestInput(raw: string): {
  manifest: Record<string, unknown>;
  signature: string;
} {
  const parsed = JSON.parse(raw) as unknown;
  if (!parsed || typeof parsed !== "object") {
    throw new Error("invalid_json");
  }
  const obj = parsed as Record<string, unknown>;
  if (
    obj.manifest &&
    typeof obj.manifest === "object" &&
    typeof obj.signature === "string"
  ) {
    return {
      manifest: obj.manifest as Record<string, unknown>,
      signature: obj.signature,
    };
  }
  throw new Error("missing_manifest_or_signature");
}

export function VerifyPackView({ initialCode }: VerifyPackViewProps) {
  const { t } = useLocale();
  const [codeInput, setCodeInput] = useState(initialCode ?? "");
  const [manifestText, setManifestText] = useState("");
  const [signatureInput, setSignatureInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<VerifyOut | null>(null);
  const [localPdfHash, setLocalPdfHash] = useState<string | null>(null);
  const [localPdfName, setLocalPdfName] = useState<string | null>(null);

  const runCodeLookup = useCallback(
    async (code: string) => {
      const trimmed = code.trim();
      if (!trimmed) return;
      setLoading(true);
      setError(null);
      try {
        const res = await verifyPackByCode(trimmed);
        setResult(res);
      } catch (err) {
        setResult(null);
        if (err instanceof ApiError && err.status === 404) {
          setError(t("verify.notFound"));
        } else {
          setError(err instanceof Error ? err.message : t("verify.errorGeneric"));
        }
      } finally {
        setLoading(false);
      }
    },
    [t],
  );

  useEffect(() => {
    if (!initialCode) return;
    let active = true;
    Promise.resolve().then(() => {
      if (active) void runCodeLookup(initialCode);
    });
    return () => {
      active = false;
    };
  }, [initialCode, runCodeLookup]);

  async function handleCodeSubmit(e: React.FormEvent) {
    e.preventDefault();
    await runCodeLookup(codeInput);
  }

  async function handleManifestFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(null);
    try {
      const text = await file.text();
      setManifestText(text);
      const parsed = JSON.parse(text) as Record<string, unknown>;
      if (typeof parsed.signature === "string") {
        setSignatureInput(parsed.signature);
      }
    } catch {
      setError(t("verify.invalidJson"));
    }
  }

  async function handleManifestSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      let manifest: Record<string, unknown>;
      let signature: string;
      const trimmed = manifestText.trim();
      if (!trimmed) {
        setError(t("verify.invalidJson"));
        setLoading(false);
        return;
      }
      const parsed = JSON.parse(trimmed) as Record<string, unknown>;
      if (parsed.manifest && typeof parsed.manifest === "object" && typeof parsed.signature === "string") {
        const bundle = parseManifestInput(trimmed);
        manifest = bundle.manifest;
        signature = signatureInput.trim() || bundle.signature;
      } else {
        manifest = parsed;
        signature = signatureInput.trim();
      }
      if (!signature) {
        setError(t("verify.missingSignature"));
        setLoading(false);
        return;
      }
      const res = await verifyPackManifest({ manifest, signature });
      setResult(res);
    } catch (err) {
      setResult(null);
      setError(err instanceof Error ? err.message : t("verify.invalidJson"));
    } finally {
      setLoading(false);
    }
  }

  async function handlePdfHashCheck(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const buf = await file.arrayBuffer();
    const hex = await sha256Hex(new Uint8Array(buf));
    setLocalPdfName(file.name);
    setLocalPdfHash(hex);
  }

  const pdfMatches =
    Boolean(localPdfHash && result?.pdf_sha256) &&
    localPdfHash?.toLowerCase() === result?.pdf_sha256?.toLowerCase();

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <Badge tone="emerald">{t("verify.badge")}</Badge>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("verify.title")}
        </h1>
        <p className="max-w-2xl text-[15px] text-ink-muted sm:text-base">
          {t("verify.subtitle")}
        </p>
      </div>

      {error && (
        <div role="alert" className="rounded-2xl border border-danger/30 bg-danger-soft px-4 py-3 text-sm font-medium text-danger">
          {error}
        </div>
      )}

      {result && (
        <Card
          className={
            result.valid
              ? "border-emerald/40 bg-emerald-soft/40 space-y-4"
              : "border-danger/40 bg-danger-soft/50 space-y-4"
          }
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg font-bold text-ink-strong">
              {result.valid ? t("verify.statusValid") : t("verify.statusInvalid")}
            </h2>
            <Badge tone={result.valid ? "emerald" : "danger"}>
              {result.valid ? t("verify.badgeValid") : t("verify.badgeInvalid")}
            </Badge>
          </div>

          {result.broken_seq !== null && result.broken_seq !== undefined && (
            <p className="rounded-xl border border-danger/30 bg-white px-3.5 py-2.5 text-sm font-semibold text-danger">
              {t("verify.brokenAtSeq", { seq: result.broken_seq })}
            </p>
          )}

          {result.reason && !result.valid && (
            <p className="text-sm text-ink-strong">
              {t("verify.reasonLabel")}: <code>{result.reason}</code>
            </p>
          )}

          <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
            <div className="rounded-xl border border-line bg-white p-3">
              <dt className="text-xs text-ink-muted">{t("verify.signatureLabel")}</dt>
              <dd className="mt-1 font-semibold text-ink-strong">
                {result.signature_valid ? t("verify.pass") : t("verify.fail")}
              </dd>
            </div>
            <div className="rounded-xl border border-line bg-white p-3">
              <dt className="text-xs text-ink-muted">{t("verify.chainLabel")}</dt>
              <dd className="mt-1 font-semibold text-ink-strong">
                {result.chain_valid ? t("verify.pass") : t("verify.fail")}
              </dd>
            </div>
            <div className="rounded-xl border border-line bg-white p-3">
              <dt className="text-xs text-ink-muted">{t("verify.receiptsLabel")}</dt>
              <dd className="mt-1 font-semibold text-ink-strong">
                {result.receipts_valid ? t("verify.pass") : t("verify.fail")}
              </dd>
            </div>
            <div className="rounded-xl border border-line bg-white p-3">
              <dt className="text-xs text-ink-muted">{t("verify.itemCountLabel")}</dt>
              <dd className="mt-1 font-semibold text-ink-strong">{result.item_count}</dd>
            </div>
            <div className="rounded-xl border border-line bg-white p-3">
              <dt className="text-xs text-ink-muted">{t("verify.signerLabel")}</dt>
              <dd className="mt-1 font-mono text-xs text-ink-strong break-all">
                {result.signer_key_id || "—"}
              </dd>
            </div>
            <div className="rounded-xl border border-line bg-white p-3">
              <dt className="text-xs text-ink-muted">{t("verify.issuedAtLabel")}</dt>
              <dd className="mt-1 text-ink-strong">
                {result.issued_at ? new Date(result.issued_at).toLocaleString() : "—"}
              </dd>
            </div>
          </dl>

          {result.pdf_sha256 && (
            <p className="text-xs text-ink-muted break-all">
              {t("verify.expectedPdfHash")}: <code>{result.pdf_sha256}</code>
            </p>
          )}
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card className="space-y-4">
          <h2 className="text-base font-semibold text-ink-strong">
            {t("verify.byCodeTitle")}
          </h2>
          <form onSubmit={handleCodeSubmit} className="space-y-3">
            <Input
              label={t("verify.codeLabel")}
              value={codeInput}
              onChange={(e) => setCodeInput(e.target.value)}
              placeholder="ZGL-..."
            />
            <Button type="submit" variant="primary" disabled={loading || !codeInput.trim()}>
              {loading ? t("verify.checking") : t("verify.verifyCodeBtn")}
            </Button>
          </form>
        </Card>

        <Card className="space-y-4">
          <h2 className="text-base font-semibold text-ink-strong">
            {t("verify.pdfHashTitle")}
          </h2>
          <p className="text-sm text-ink-muted">{t("verify.pdfHashHint")}</p>
          <Input
            label={t("verify.pdfFileLabel")}
            type="file"
            accept="application/pdf,.pdf"
            onChange={(e) => void handlePdfHashCheck(e)}
          />
          {localPdfHash && (
            <div className="rounded-xl border border-line bg-cream-light p-3 text-xs space-y-1">
              <p className="font-semibold text-ink-strong">{localPdfName}</p>
              <p className="break-all text-ink-muted">
                SHA-256: <code>{localPdfHash}</code>
              </p>
              {result?.pdf_sha256 && (
                <p className={pdfMatches ? "font-semibold text-emerald-strong" : "font-semibold text-danger"}>
                  {pdfMatches ? t("verify.pdfHashMatch") : t("verify.pdfHashMismatch")}
                </p>
              )}
            </div>
          )}
        </Card>
      </div>

      <Card className="space-y-4">
        <h2 className="text-base font-semibold text-ink-strong">
          {t("verify.byManifestTitle")}
        </h2>
        <p className="text-sm text-ink-muted">{t("verify.byManifestHint")}</p>
        <form onSubmit={handleManifestSubmit} className="space-y-4">
          <Input
            label={t("verify.manifestFileLabel")}
            type="file"
            accept=".json,application/json"
            onChange={(e) => void handleManifestFile(e)}
          />
          <label className="block space-y-1.5 text-sm font-medium text-ink-strong">
            <span>{t("verify.manifestJsonLabel")}</span>
            <textarea
              rows={6}
              value={manifestText}
              onChange={(e) => setManifestText(e.target.value)}
              placeholder='{"manifest": {...}, "signature": "..."}'
              className="w-full rounded-xl border border-line-strong bg-cream-light p-3 font-mono text-xs text-ink-strong"
            />
          </label>
          <Input
            label={t("verify.signatureInputLabel")}
            value={signatureInput}
            onChange={(e) => setSignatureInput(e.target.value)}
            placeholder={t("verify.signaturePlaceholder")}
          />
          <Button type="submit" variant="primary" disabled={loading || !manifestText.trim()}>
            {loading ? t("verify.checking") : t("verify.verifyManifestBtn")}
          </Button>
        </form>
      </Card>
    </div>
  );
}
