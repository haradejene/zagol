"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Input } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import {
  ApiError,
  checkPhotoHash,
  createTakedownPack,
  deletePhotoHash,
  getCodeRedSteps,
  listPhotoHashes,
  registerPhotoHash,
  setGroupBlocklist,
} from "@/lib/api";
import { computePerceptualHash } from "@/lib/hashing";
import type {
  CodeRedStepsOut,
  HashCheckOut,
  HashOut,
  PlatformPackOut,
} from "@/types";

type Tab = "shield" | "codered";
type Platform = "tiktok" | "facebook" | "instagram" | "telegram" | "youtube";

const PLATFORMS: { id: Platform; label: string }[] = [
  { id: "tiktok", label: "TikTok" },
  { id: "facebook", label: "Facebook" },
  { id: "instagram", label: "Instagram" },
  { id: "telegram", label: "Telegram" },
  { id: "youtube", label: "YouTube" },
];

const TAKE_IT_DOWN_URL = "https://takeitdown.ncmec.org/";
const STOPNCII_URL = "https://stopncii.org/";

export default function PhotoProtectionPage() {
  const { locale, t } = useLocale();
  const [tab, setTab] = useState<Tab>("shield");

  // Photo Shield state (only perceptual hashes ever leave the device)
  const [hashes, setHashes] = useState<HashOut[]>([]);
  const [dHash, setDHash] = useState<string | null>(null);
  const [under18, setUnder18] = useState(false);
  const [shareWithGroups, setShareWithGroups] = useState(false);
  const [checkResult, setCheckResult] = useState<HashCheckOut | null>(null);
  const [shieldStatus, setShieldStatus] = useState<string | null>(null);
  const [shieldError, setShieldError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Telegram group blocklist opt-in
  const [groupChatId, setGroupChatId] = useState("");
  const [groupEnabled, setGroupEnabled] = useState(true);
  const [groupNote, setGroupNote] = useState<string | null>(null);

  // Code Red state
  const [stepsData, setStepsData] = useState<CodeRedStepsOut | null>(null);
  const [selectedPlatforms, setSelectedPlatforms] = useState<Set<Platform>>(
    new Set(["telegram", "tiktok"]),
  );
  const [urlsText, setUrlsText] = useState("");
  const [handlesText, setHandlesText] = useState("");
  const [dateFirstSeen, setDateFirstSeen] = useState("");
  const [neutralSummary, setNeutralSummary] = useState("");
  const [packs, setPacks] = useState<PlatformPackOut[]>([]);
  const [submittedPlatforms, setSubmittedPlatforms] = useState<Set<string>>(new Set());
  const [copiedPlatform, setCopiedPlatform] = useState<string | null>(null);
  const [coderedError, setCoderedError] = useState<string | null>(null);
  const [coderedBusy, setCoderedBusy] = useState(false);

  const loadHashes = useCallback(async () => {
    try {
      const rows = await listPhotoHashes();
      setHashes(rows);
    } catch {
      // Unreachable or not signed in
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.resolve().then(() => {
      if (!active) return;
      void loadHashes();
      void getCodeRedSteps(locale)
        .then((data) => {
          if (active) setStepsData(data);
        })
        .catch(() => undefined);
    });
    return () => {
      active = false;
    };
  }, [loadHashes, locale]);

  async function handleFileSelect(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setShieldError(null);
    setShieldStatus(null);
    setCheckResult(null);
    try {
      const computedDHash = await computePerceptualHash(file);
      setDHash(computedDHash);
      setShieldStatus(t("photo.hashComputed"));
    } catch {
      setShieldError(t("photo.invalidImage"));
    } finally {
      setBusy(false);
    }
  }

  async function handleRegisterHash() {
    if (!dHash || under18) return;
    setBusy(true);
    setShieldError(null);
    setShieldStatus(null);
    try {
      const created = await registerPhotoHash({
        algo: "dhash",
        hash_hex: dHash,
        share_with_groups: shareWithGroups,
        under_18: false,
        lang: locale,
      });
      setHashes((prev) => [created, ...prev]);
      setShieldStatus(t("photo.hashSaved"));
    } catch (err) {
      setShieldError(
        err instanceof ApiError ? err.message : t("photo.registerFailed"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleCheckHash() {
    if (!dHash || under18) return;
    setBusy(true);
    setShieldError(null);
    setShieldStatus(null);
    try {
      const res = await checkPhotoHash({
        algo: "dhash",
        hash_hex: dHash,
        under_18: false,
        lang: locale,
      });
      setCheckResult(res);
    } catch (err) {
      setShieldError(
        err instanceof ApiError ? err.message : t("photo.checkFailed"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteHash(id: string) {
    setBusy(true);
    setShieldError(null);
    try {
      await deletePhotoHash(id);
      setHashes((prev) => prev.filter((h) => h.id !== id));
    } catch (err) {
      setShieldError(err instanceof Error ? err.message : t("photo.deleteFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleGroupBlocklist(e: React.FormEvent) {
    e.preventDefault();
    const parsed = Number(groupChatId.trim());
    if (!Number.isInteger(parsed)) {
      setGroupNote(t("photo.invalidChatId"));
      return;
    }
    setBusy(true);
    setGroupNote(null);
    try {
      const res = await setGroupBlocklist({
        telegram_chat_id: parsed,
        enabled: groupEnabled,
      });
      setGroupNote(
        res.enabled ? t("photo.groupEnabled") : t("photo.groupDisabled"),
      );
    } catch (err) {
      setGroupNote(err instanceof Error ? err.message : t("photo.groupFailed"));
    } finally {
      setBusy(false);
    }
  }

  function togglePlatform(p: Platform) {
    setSelectedPlatforms((prev) => {
      const next = new Set(prev);
      if (next.has(p)) next.delete(p);
      else next.add(p);
      return next;
    });
  }

  async function handleBuildTakedown(e: React.FormEvent) {
    e.preventDefault();
    if (selectedPlatforms.size === 0) return;
    setCoderedBusy(true);
    setCoderedError(null);
    try {
      const splitList = (raw: string) =>
        raw
          .split(/[\n,]+/)
          .map((s) => s.trim())
          .filter(Boolean);
      const out = await createTakedownPack({
        platforms: Array.from(selectedPlatforms),
        urls: splitList(urlsText),
        account_handles: splitList(handlesText),
        date_first_seen: dateFirstSeen.trim(),
        neutral_summary: neutralSummary.trim(),
        lang: locale,
      });
      setPacks(out.packs);
    } catch (err) {
      setCoderedError(
        err instanceof Error ? err.message : t("codered.packFailed"),
      );
    } finally {
      setCoderedBusy(false);
    }
  }

  async function handleCopyPack(platform: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedPlatform(platform);
    } catch {
      setCopiedPlatform(null);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("photo.title")}
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">
          {t("photo.subtitle")}
        </p>
      </div>

      <div className="flex flex-wrap gap-2" role="tablist" aria-label={t("photo.tabsLabel")}>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "shield"}
          onClick={() => setTab("shield")}
          className={`min-h-11 cursor-pointer rounded-xl px-4 text-sm font-semibold transition-colors ${
            tab === "shield"
              ? "bg-emerald text-white"
              : "border border-line bg-white text-ink-strong hover:bg-cream-light"
          }`}
        >
          {t("photo.tabShield")}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "codered"}
          onClick={() => setTab("codered")}
          className={`min-h-11 cursor-pointer rounded-xl px-4 text-sm font-semibold transition-colors ${
            tab === "codered"
              ? "bg-danger text-white"
              : "border border-line bg-white text-ink-strong hover:bg-cream-light"
          }`}
        >
          {t("photo.tabCodeRed")}
        </button>
      </div>

      {tab === "shield" ? (
        <div className="space-y-6">
          <Card className="space-y-3 border-emerald/25 bg-emerald-soft/30">
            <h2 className="text-base font-semibold text-ink-strong">
              {t("photo.whatHappensTitle")}
            </h2>
            <ol className="list-decimal space-y-2 pl-5 text-sm leading-relaxed text-ink-muted">
              <li>{t("photo.whatHappensCompute")}</li>
              <li>{t("photo.whatHappensSave")}</li>
              <li>{t("photo.whatHappensCheck")}</li>
              <li>{t("photo.whatHappensLimits")}</li>
            </ol>
          </Card>

          <Card className="space-y-4">
            <label className="flex min-h-11 cursor-pointer items-center gap-3 rounded-xl border border-line bg-cream-light px-3.5 py-2.5">
              <input
                type="checkbox"
                checked={under18}
                onChange={(e) => setUnder18(e.target.checked)}
                className="h-5 w-5 accent-danger"
              />
              <span className="text-sm font-medium text-ink-strong">
                {t("photo.under18Label")}
              </span>
            </label>

            {under18 && (
              <div
                role="status"
                className="space-y-2 rounded-2xl border border-danger/30 bg-danger-soft/60 p-4 text-sm text-ink-strong"
              >
                <p className="font-semibold text-danger">{t("photo.under18Title")}</p>
                <p>{t("photo.under18Guidance")}</p>
                <a
                  href={TAKE_IT_DOWN_URL}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex min-h-11 items-center font-semibold text-emerald-strong underline"
                >
                  {t("photo.takeItDownLink")}
                </a>
              </div>
            )}

            <Input
              label={t("photo.pickImageLabel")}
              type="file"
              accept="image/*"
              onChange={(e) => void handleFileSelect(e)}
            />

            {dHash && (
              <div className="rounded-xl border border-line bg-cream-light p-3 text-xs text-ink-muted">
                <p className="font-semibold text-ink-strong">{t("photo.localFingerprint")}</p>
                <p className="mt-1 font-mono break-all">dHash: {dHash}</p>
              </div>
            )}

            <label className="flex min-h-11 cursor-pointer items-center gap-3">
              <input
                type="checkbox"
                checked={shareWithGroups}
                onChange={(e) => setShareWithGroups(e.target.checked)}
                className="h-5 w-5 accent-emerald"
              />
              <span className="text-sm text-ink-strong">{t("photo.shareGroupsLabel")}</span>
            </label>
            <p className="text-xs leading-relaxed text-ink-muted">
              {t("photo.shareGroupsHint")}
            </p>

            {shieldStatus && (
              <div role="status" className="rounded-xl border border-emerald/25 bg-emerald-soft px-3.5 py-2.5 text-sm font-medium text-emerald-strong">
                {shieldStatus}
              </div>
            )}

            {shieldError && (
              <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-sm font-medium text-danger">
                {shieldError}
              </div>
            )}

            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="primary"
                disabled={busy || !dHash || under18}
                onClick={() => void handleRegisterHash()}
              >
                {t("photo.saveFingerprint")}
              </Button>
              <Button
                type="button"
                variant="secondary"
                disabled={busy || !dHash || under18}
                onClick={() => void handleCheckHash()}
              >
                {t("photo.checkMatch")}
              </Button>
            </div>
          </Card>

          {checkResult && (
            <Card className="space-y-3 border-emerald/30 bg-emerald-soft/40">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-semibold text-ink-strong">
                  {checkResult.matched ? t("photo.matchFound") : t("photo.noMatchFound")}
                </h2>
                <Badge tone={checkResult.matched ? "danger" : "emerald"}>
                  {Math.round(checkResult.best_similarity * 100)}%
                </Badge>
              </div>
              {checkResult.min_distance !== null && checkResult.min_distance !== undefined && (
                <p className="text-xs text-ink-muted">
                  Hamming distance: {checkResult.min_distance}
                </p>
              )}
              <p className="text-sm text-ink-muted">{checkResult.honest_limits}</p>
              <p className="text-sm text-ink-strong">{checkResult.stopncii_guidance}</p>
              <a
                href={checkResult.stopncii_url || STOPNCII_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex min-h-11 items-center text-sm font-semibold text-emerald-strong underline"
              >
                {t("photo.stopnciiLink")}
              </a>
            </Card>
          )}

          <Card className="space-y-3">
            <h2 className="text-base font-semibold text-ink-strong">
              {t("photo.savedListTitle")} ({hashes.length})
            </h2>
            {hashes.length === 0 ? (
              <p className="text-sm text-ink-muted">{t("photo.savedEmpty")}</p>
            ) : (
              <ul className="space-y-2">
                {hashes.map((h) => (
                  <li
                    key={h.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-cream-light px-3.5 py-2.5"
                  >
                    <div className="space-y-0.5">
                      <p className="font-mono text-xs font-semibold text-ink-strong">
                        {h.algo.toUpperCase()} · {h.hash_hex}
                      </p>
                      <p className="text-xs text-ink-muted">
                        {new Date(h.created_at).toLocaleDateString()} ·{" "}
                        {h.share_with_groups ? t("photo.groupsOn") : t("photo.groupsOff")}
                      </p>
                    </div>
                    <Button
                      type="button"
                      variant="danger"
                      size="sm"
                      disabled={busy}
                      onClick={() => void handleDeleteHash(h.id)}
                    >
                      {t("photo.remove")}
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card className="space-y-3">
            <h2 className="text-base font-semibold text-ink-strong">
              {t("photo.groupBlocklistTitle")}
            </h2>
            <p className="text-sm text-ink-muted">{t("photo.groupBlocklistHint")}</p>
            <form onSubmit={handleGroupBlocklist} className="flex flex-wrap items-end gap-3">
              <div className="min-w-[200px] flex-1">
                <Input
                  label={t("photo.chatIdLabel")}
                  value={groupChatId}
                  onChange={(e) => setGroupChatId(e.target.value)}
                  placeholder="-1001234567890"
                />
              </div>
              <label className="flex min-h-12 cursor-pointer items-center gap-2 text-sm text-ink-strong">
                <input
                  type="checkbox"
                  checked={groupEnabled}
                  onChange={(e) => setGroupEnabled(e.target.checked)}
                  className="h-5 w-5 accent-emerald"
                />
                {t("photo.groupToggle")}
              </label>
              <Button type="submit" variant="secondary" disabled={busy || !groupChatId.trim()}>
                {t("photo.groupSave")}
              </Button>
            </form>
            {groupNote && <p className="text-sm font-medium text-emerald-strong">{groupNote}</p>}
          </Card>
        </div>
      ) : (
        <div className="space-y-6">
          {stepsData && (
            <Card className="space-y-3 border-danger/30 bg-danger-soft/30">
              <h2 className="text-lg font-bold text-ink-strong">{t("codered.stepsTitle")}</h2>
              <ol className="list-decimal space-y-2 pl-5 text-sm text-ink-strong">
                {stepsData.steps.map((step, idx) => (
                  <li key={idx}>{step}</li>
                ))}
              </ol>
              <p className="text-xs text-ink-muted">{stepsData.honest_limits}</p>
              <div className="flex flex-wrap gap-4 pt-1">
                <a
                  href={stepsData.stopncii_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex min-h-11 items-center text-sm font-semibold text-emerald-strong underline"
                >
                  {t("photo.stopnciiLink")}
                </a>
                <a
                  href={stepsData.take_it_down_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex min-h-11 items-center text-sm font-semibold text-emerald-strong underline"
                >
                  {t("photo.takeItDownLink")}
                </a>
              </div>
            </Card>
          )}

          <Card className="space-y-4">
            <h2 className="text-base font-semibold text-ink-strong">
              {t("codered.packTitle")}
            </h2>
            <p className="text-sm text-ink-muted">{t("codered.packHint")}</p>

            {coderedError && (
              <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-sm text-danger">
                {coderedError}
              </div>
            )}

            <form onSubmit={handleBuildTakedown} className="space-y-4">
              <div className="space-y-2">
                <span className="block text-sm font-medium text-ink-strong">
                  {t("codered.platformsLabel")}
                </span>
                <div className="flex flex-wrap gap-2">
                  {PLATFORMS.map((p) => {
                    const active = selectedPlatforms.has(p.id);
                    return (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => togglePlatform(p.id)}
                        className={`min-h-11 cursor-pointer rounded-xl border px-3.5 text-sm font-medium ${
                          active
                            ? "border-emerald bg-emerald-soft text-emerald-strong"
                            : "border-line bg-white text-ink-strong"
                        }`}
                      >
                        {p.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <Input
                  label={t("codered.urlsLabel")}
                  value={urlsText}
                  onChange={(e) => setUrlsText(e.target.value)}
                  placeholder="https://..."
                />
                <Input
                  label={t("codered.handlesLabel")}
                  value={handlesText}
                  onChange={(e) => setHandlesText(e.target.value)}
                  placeholder="@account"
                />
              </div>

              <Input
                label={t("codered.dateLabel")}
                value={dateFirstSeen}
                onChange={(e) => setDateFirstSeen(e.target.value)}
                placeholder="2026-12-01"
              />

              <label className="block space-y-1.5 text-sm font-medium text-ink-strong">
                <span>{t("codered.summaryLabel")}</span>
                <textarea
                  rows={3}
                  value={neutralSummary}
                  onChange={(e) => setNeutralSummary(e.target.value)}
                  placeholder={t("codered.summaryPlaceholder")}
                  className="w-full rounded-xl border border-line-strong bg-cream-light p-3 text-sm text-ink-strong"
                />
              </label>

              <Button
                type="submit"
                variant="primary"
                disabled={coderedBusy || selectedPlatforms.size === 0}
              >
                {coderedBusy ? t("codered.building") : t("codered.buildBtn")}
              </Button>
            </form>
          </Card>

          {packs.length > 0 && (
            <div className="space-y-4">
              <h2 className="text-base font-semibold text-ink-strong">
                {t("codered.trackerTitle")}
              </h2>
              {packs.map((pack) => {
                const done = submittedPlatforms.has(pack.platform);
                return (
                  <Card key={pack.platform} className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="text-base font-bold capitalize text-ink-strong">
                          {pack.platform}
                        </h3>
                        <Badge tone="cream">{pack.report_category}</Badge>
                        {pack.todo_verify && (
                          <Badge tone="pink">{t("codered.todoVerify")}</Badge>
                        )}
                      </div>
                      <span className="text-xs text-ink-muted">
                        {t("codered.followupLabel")}:{" "}
                        {new Date(pack.followup_at).toLocaleDateString()}
                      </span>
                    </div>

                    <pre className="whitespace-pre-wrap rounded-xl border border-line bg-cream-light p-3 text-xs text-ink-strong">
                      {pack.text}
                    </pre>

                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        onClick={() => void handleCopyPack(pack.platform, pack.text)}
                      >
                        {copiedPlatform === pack.platform
                          ? t("packs.copied")
                          : t("codered.copyText")}
                      </Button>

                      <label className="flex min-h-11 cursor-pointer items-center gap-2 text-sm text-ink-strong">
                        <input
                          type="checkbox"
                          checked={done}
                          onChange={() =>
                            setSubmittedPlatforms((prev) => {
                              const next = new Set(prev);
                              if (next.has(pack.platform)) next.delete(pack.platform);
                              else next.add(pack.platform);
                              return next;
                            })
                          }
                          className="h-5 w-5 accent-emerald"
                        />
                        {t("codered.markSubmitted")}
                      </label>
                    </div>
                  </Card>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
