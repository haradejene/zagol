"use client";

import { asCaseStatus, asEvidenceSource } from "@/lib/api/narrow";
import { useCallback, useEffect, useMemo, useState } from "react";
import { clearEvidenceDraft, peekEvidenceDraft } from "@/lib/detector/evidenceDraft";
import type {
  Case,
  CaseCategory,
  Evidence,
  ItemOut,
  Severity,
} from "@/types";
import { Button, Card, Input, Modal } from "@/components/ui";
import {
  BlurredItem,
  CaseCard,
  CaseFacts,
  CaseNotes,
  EvidenceChecklist,
  ExportPackModal,
  ShareAdvocateModal,
  SharedCasesPanel,
  type NotesAppend,
} from "@/components/evidence";
import { useAuth } from "@/hooks/useAuth";
import { useLocale } from "@/hooks/useLocale";
import { loadTemplates, type TemplatePack } from "@/lib/content";
import {
  discardOutboxEntry,
  enqueueSealedItem,
  flushOutbox,
  isNetworkFailure,
  listOutbox,
  subscribeOutbox,
  type OutboxEntry,
} from "@/lib/vault/outbox";
import { mergeFacts, summarizeOnDevice } from "@/lib/vault/readForMe";
import {
  ApiError,
  createCase,
  deleteCase,
  deleteItem,
  downloadItemBlob,
  getCaseChain,
  listCaseItems,
  uploadEncryptedItem,
} from "@/lib/api";
import {
  clearUnlockedVaultKeys,
  encryptCaseTitle,
  getUnlockedVaultKeys,
  sealVaultItem,
  senderTagFor,
  unsealVaultItem,
  verifyCaseChainAndReceipts,
  type UnlockedVaultKeys,
} from "@/lib/crypto";
import { listOwnCases } from "@/lib/vault/ownCases";

function mapItemOutToUi(it: ItemOut): Evidence {
  return {
    id: it.id,
    caseId: it.case_id,
    seq: it.seq,
    type: it.mime.startsWith("image/") ? "screenshot" : "message",
    // Locale key: the item card shows "Encrypted <category> item" in her language.
    title: `ev.cat.${it.category}`,
    sourcePlatform: asEvidenceSource(it.source),
    capturedAt: it.captured_at,
    sha256: it.item_hash,
    itemHash: it.item_hash,
    chainHash: it.chain_hash,
    wrappedItemKey: it.wrapped_item_key,
    senderCt: it.sender_ct,
    mime: it.mime,
    isSensitive: true,
    category: it.category,
    severity: it.severity,
  };
}

interface ItemFilters {
  category: "" | CaseCategory;
  severity: "" | Severity;
  since: string; // yyyy-mm-dd from the date input
  until: string;
  senderTag: string; // keyed HMAC of the sender she searched for; the server matches it blind
}
const NO_FILTERS: ItemFilters = { category: "", severity: "", since: "", until: "", senderTag: "" };

function toQuery(f: ItemFilters) {
  return {
    category: f.category || undefined,
    severity: f.severity || undefined,
    since: f.since ? `${f.since}T00:00:00Z` : undefined,
    until: f.until ? `${f.until}T23:59:59Z` : undefined,
    sender_tag: f.senderTag || undefined,
  };
}

const CATEGORY_OPTIONS: CaseCategory[] = [
  "sextortion",
  "threat",
  "harassment",
  "doxxing_threat",
  "stalking",
  "impersonation",
  "other",
];
const SEVERITY_OPTIONS: Severity[] = ["critical", "high", "medium", "low"];

type ChainStatus = { key: string; vars: Record<string, string | number> };
function chainStatusFor(
  count: number,
  v: { chainValid: boolean; receiptsValid: boolean; brokenSeq?: number | null },
): ChainStatus {
  return v.chainValid && v.receiptsValid
    ? { key: "ev.chainOk", vars: { n: count } }
    : {
        key: "ev.chainBroken",
        vars: { seq: v.brokenSeq ?? "?", chain: String(v.chainValid), receipts: String(v.receiptsValid) },
      };
}

export default function EvidencePage() {
  const { session } = useAuth();
  const [unlockedKeys, setUnlockedKeys] = useState<UnlockedVaultKeys | null>(
    () => getUnlockedVaultKeys(),
  );

  const [cases, setCases] = useState<Case[]>([]);
  const [selectedCaseId, setSelectedCaseId] = useState<string>("");
  const [items, setItems] = useState<Evidence[]>([]);
  const [chainStatus, setChainStatus] = useState<ChainStatus | null>(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [severityFilter, setSeverityFilter] = useState<"all" | Severity>("all");

  const [newCaseOpen, setNewCaseOpen] = useState(false);
  const [newCaseTitle, setNewCaseTitle] = useState("");
  const [newItemOpen, setNewItemOpen] = useState(false);
  const [itemBody, setItemBody] = useState(() => peekEvidenceDraft()?.text ?? "");
  const [itemFile, setItemFile] = useState<File | null>(null);
  const [itemSender, setItemSender] = useState("");
  const [itemCategory, setItemCategory] = useState<CaseCategory>(
    () => peekEvidenceDraft()?.category ?? "sextortion",
  );
  const [itemSeverity, setItemSeverity] = useState<Severity>(() => peekEvidenceDraft()?.severity ?? "high");

  const [shareModalCaseId, setShareModalCaseId] = useState<string | null>(null);
  const [shareRefreshKey, setShareRefreshKey] = useState(0);
  const [exportCase, setExportCase] = useState<Case | null>(null);
  const [bannerNote, setBannerNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // F4: item filters (applied by the server on metadata only; the sender is a blind tag).
  const [filters, setFilters] = useState<ItemFilters>(NO_FILTERS);
  const [senderQuery, setSenderQuery] = useState("");
  const [notesAppend, setNotesAppend] = useState<NotesAppend | null>(null);
  const [queued, setQueued] = useState<OutboxEntry[]>([]);

  // Summary and checklist wording comes from the reviewed templates.
  const { locale, t } = useLocale();
  const [packs, setPacks] = useState<{ own: TemplatePack; en: TemplatePack } | null>(null);
  useEffect(() => {
    Promise.all([loadTemplates(locale), loadTemplates("en")])
      .then(([own, en]) => setPacks({ own, en }))
      .catch(() => setPacks(null));
  }, [locale]);

  // "Save as evidence" from the detector: the text arrives in memory only (F3). The form opens
  // pre-filled as soon as a case is selected; closing or sending it drops the draft.
  const [draft, setDraft] = useState(() => peekEvidenceDraft());
  const draftOpen = Boolean(draft && selectedCaseId);
  function dropDraft() {
    if (!draft) return;
    clearEvidenceDraft();
    setDraft(null);
  }

  const loadVaultCases = useCallback(
    async (keys: UnlockedVaultKeys) => {
      // Only cases the open PIN can decrypt: the decoy vault never hints at the real one (FR-SAF-4).
      const own = await listOwnCases(keys);
      const mapped: Case[] = own.map(({ raw: c, title }) => ({
        id: c.id,
        title,
        category: "other",
        severity: "medium",
        status: asCaseStatus(c.status),
        createdAt: c.created_at,
        updatedAt: c.updated_at,
        sharedWithAdvocate: c.share_mode !== "none",
        evidenceCount: c.item_count,
        nextSeq: c.next_seq,
        genesisHash: c.genesis_hash,
        lastChainHash: c.last_chain_hash,
      }));
      setCases(mapped);
      if (mapped.length > 0) {
        setSelectedCaseId((prev) =>
          mapped.some((m) => m.id === prev) ? prev : mapped[0].id,
        );
      } else {
        setSelectedCaseId("");
        setItems([]);
      }
    },
    [],
  );

  const loadItemsForCase = useCallback(async (caseId: string) => {
    if (!caseId) return;
    const rawItems = await listCaseItems(caseId, toQuery(filters));
    setItems(rawItems.map(mapItemOutToUi));
    const chain = await getCaseChain(caseId);
    const verified = await verifyCaseChainAndReceipts(chain);
    setChainStatus(chainStatusFor(chain.items.length, verified));
  }, [filters]);

  useEffect(() => {
    if (!session?.userId) return;
    let active = true;
    const existing = getUnlockedVaultKeys(session.userId);
    if (!existing) return;
    Promise.resolve().then(() => {
      if (!active) return;
      setUnlockedKeys(existing);
      void loadVaultCases(existing);
    });
    return () => {
      active = false;
    };
  }, [session?.userId, loadVaultCases]);

  useEffect(() => {
    if (!unlockedKeys || !selectedCaseId) return;
    let active = true;
    Promise.all([listCaseItems(selectedCaseId, toQuery(filters)), getCaseChain(selectedCaseId)])
      .then(async ([rawItems, chain]) => {
        if (!active) return;
        setItems(rawItems.map(mapItemOutToUi));
        const verified = await verifyCaseChainAndReceipts(chain);
        if (!active) return;
        setChainStatus(chainStatusFor(chain.items.length, verified));
      })
      .catch(() => {
        // Offline or unreachable
      });
    return () => {
      active = false;
    };
  }, [unlockedKeys, selectedCaseId, filters]);

  // Offline queue (FR-CHN-1): only entries for cases this PIN opened are shown, so the decoy
  // vault never hints at the real one.
  const ownCaseIds = useMemo(() => new Set(cases.map((c) => c.id)), [cases]);
  const userId = unlockedKeys?.userId;
  const refreshQueue = useCallback(() => {
    if (!userId) return;
    listOutbox(userId)
      .then((all) => setQueued(all.filter((e) => ownCaseIds.has(e.caseId))))
      .catch(() => setQueued([]));
  }, [userId, ownCaseIds]);

  const flushQueue = useCallback(async () => {
    if (!unlockedKeys || !navigator.onLine) return;
    const { sent } = await flushOutbox(unlockedKeys.userId).catch(() => ({ sent: 0 }));
    refreshQueue();
    if (sent > 0) {
      setBannerNote(`${sent} saved item(s) uploaded.`);
      await loadVaultCases(unlockedKeys).catch(() => undefined);
      if (selectedCaseId) await loadItemsForCase(selectedCaseId).catch(() => undefined);
    }
  }, [unlockedKeys, refreshQueue, loadVaultCases, loadItemsForCase, selectedCaseId]);

  useEffect(() => {
    refreshQueue();
    return subscribeOutbox(refreshQueue);
  }, [refreshQueue]);

  useEffect(() => {
    const onOnline = () => void flushQueue();
    window.addEventListener("online", onOnline);
    return () => window.removeEventListener("online", onOnline);
  }, [flushQueue]);

  // Try once when the vault opens with cases loaded (items saved on an earlier visit).
  const [flushedOnOpen, setFlushedOnOpen] = useState(false);
  useEffect(() => {
    if (flushedOnOpen || cases.length === 0) return;
    Promise.resolve().then(() => {
      setFlushedOnOpen(true);
      void flushQueue();
    });
  }, [cases.length, flushedOnOpen, flushQueue]);

  /** Decrypts one item into memory. Nothing is stored. */
  const openItem = useCallback(
    async (ev: Evidence) => {
      if (!unlockedKeys || !ev.wrappedItemKey) return null;
      const ciphertext = await downloadItemBlob(ev.id);
      return unsealVaultItem({
        caseId: ev.caseId,
        itemId: ev.id,
        keys: unlockedKeys,
        wrappedItemKeyB64u: ev.wrappedItemKey,
        ciphertext,
        expectedItemHash: ev.itemHash,
        senderCtB64u: ev.senderCt,
      });
    },
    [unlockedKeys],
  );

  async function handleReadForMe(ev: Evidence): Promise<string[] | null> {
    if (!packs) return null;
    const plain = await openItem(ev);
    if (!plain || !plain.mime.startsWith("text/")) return null;
    const out = await summarizeOnDevice(plain.contentText ?? "", packs.own, packs.en);
    return out.sentences;
  }

  async function collectCaseFacts() {
    if (!packs) return mergeFacts([]);
    const found = [];
    for (const ev of items) {
      if (ev.mime && !ev.mime.startsWith("text/")) continue;
      const plain = await openItem(ev);
      if (!plain?.contentText) continue;
      found.push((await summarizeOnDevice(plain.contentText, packs.own, packs.en)).facts);
    }
    return mergeFacts(found);
  }

  async function handleSenderSearch(e: React.FormEvent) {
    e.preventDefault();
    if (!unlockedKeys) return;
    const q = senderQuery.trim();
    const senderTag = q ? await senderTagFor(q, unlockedKeys) : "";
    setFilters((f) => ({ ...f, senderTag }));
  }

  async function handlePaste() {
    try {
      const clip = await navigator.clipboard.readText();
      if (clip.trim()) setItemBody((b) => (b.trim() ? `${b}\n${clip}` : clip));
    } catch {
      setBannerNote(t("ev.pasteBlocked"));
    }
  }

  async function handleCreateCase(e: React.FormEvent) {
    e.preventDefault();
    if (!unlockedKeys || !newCaseTitle.trim()) return;
    setBusy(true);
    setBannerNote(null);
    try {
      const title_ct = await encryptCaseTitle(newCaseTitle.trim(), unlockedKeys);
      const created = await createCase({ title_ct });
      setNewCaseTitle("");
      setNewCaseOpen(false);
      await loadVaultCases(unlockedKeys);
      setSelectedCaseId(created.id);
      setBannerNote(t("ev.caseCreated"));
    } catch (err) {
      setBannerNote(err instanceof Error ? err.message : t("ev.caseCreateFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleAddEncryptedItem(e: React.FormEvent) {
    e.preventDefault();
    if (!unlockedKeys || !selectedCaseId) return;
    if (!itemBody.trim() && !itemFile) return;
    if (draft) {
      setNewItemOpen(true); // keep the form open while the draft is sealed
      dropDraft();
    }
    setBusy(true);
    setBannerNote(null);
    let sealed: Awaited<ReturnType<typeof sealVaultItem>> | null = null;
    const resetForm = () => {
      setItemBody("");
      setItemFile(null);
      setItemSender("");
      setNewItemOpen(false);
    };
    try {
      const contentBytes = itemFile
        ? new Uint8Array(await itemFile.arrayBuffer())
        : itemBody.trim();
      const mime = itemFile?.type || "text/plain";
      const activeCase = cases.find((c) => c.id === selectedCaseId);
      const expectedSeq = activeCase?.nextSeq ? activeCase.nextSeq - 1 : undefined;

      sealed = await sealVaultItem({
        caseId: selectedCaseId,
        keys: unlockedKeys,
        content: contentBytes,
        mime,
        sender: itemSender.trim() || null,
        category: itemCategory,
        severity: itemSeverity,
        expectedSeq,
      });
      const res = await uploadEncryptedItem(selectedCaseId, sealed);
      resetForm();
      await loadVaultCases(unlockedKeys);
      await loadItemsForCase(selectedCaseId);
      setBannerNote(t("ev.itemSaved", { seq: res.item.seq }));
    } catch (err) {
      if (sealed && isNetworkFailure(err)) {
        // Already sealed on this phone: keep only the ciphertext until she is back online.
        try {
          await enqueueSealedItem(selectedCaseId, unlockedKeys.userId, sealed);
          resetForm();
          setBannerNote(t("ev.queuedOffline"));
          return;
        } catch {
          // Fall through to the error below.
        }
      }
      setBannerNote(
        err instanceof ApiError
          ? t("ev.uploadError", { code: err.code, message: err.message })
          : t("ev.uploadFailed"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleRevealDecrypt(ev: Evidence) {
    const plain = await openItem(ev);
    if (!plain) return;
    const isImage = plain.mime.startsWith("image/");
    setItems((prev) =>
      prev.map((row) =>
        row.id === ev.id
          ? {
              ...row,
              decryptedContent: plain.mime.startsWith("text/")
                ? plain.contentText
                : isImage
                  ? undefined
                  : t("ev.attachment", { mime: plain.mime, bytes: plain.contentBytes.byteLength }),
              decryptedImage: isImage
                ? new Blob([plain.contentBytes.slice().buffer as ArrayBuffer], { type: plain.mime })
                : undefined,
              decryptedSender: plain.sender,
            }
          : row,
      ),
    );
  }

  async function handleDeleteItem(itemId: string) {
    if (!unlockedKeys || !selectedCaseId) return;
    setBusy(true);
    try {
      await deleteItem(itemId);
      await loadVaultCases(unlockedKeys);
      await loadItemsForCase(selectedCaseId);
      setBannerNote(t("ev.itemDeleted"));
    } catch (err) {
      setBannerNote(err instanceof Error ? err.message : t("ev.deleteFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteCase(caseId: string) {
    if (!unlockedKeys) return;
    setBusy(true);
    try {
      await deleteCase(caseId);
      await loadVaultCases(unlockedKeys);
      setBannerNote(t("ev.caseDeleted"));
    } catch (err) {
      setBannerNote(err instanceof Error ? err.message : t("ev.caseDeleteFailed"));
    } finally {
      setBusy(false);
    }
  }

  const filteredCases = useMemo(() => {
    return cases.filter((c) => {
      const matchesSeverity =
        severityFilter === "all" || c.severity === severityFilter;
      const matchesQuery =
        !searchQuery.trim() ||
        c.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
        c.id.toLowerCase().includes(searchQuery.toLowerCase());
      return matchesSeverity && matchesQuery;
    });
  }, [cases, searchQuery, severityFilter]);

  // VaultLockGate renders this page only while the vault is unlocked.
  if (!unlockedKeys) return null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
            {t("dash.nav.evidence")}
          </h1>
          <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">{t("ev.subtitle")}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              clearUnlockedVaultKeys();
              setUnlockedKeys(null);
            }}
          >
            {t("ev.lockVault")}
          </Button>
          <Button variant="primary" onClick={() => setNewCaseOpen(true)}>
            {t("ev.newCase")}
          </Button>
        </div>
      </div>

      {draft && !selectedCaseId && unlockedKeys && cases.length === 0 && (
        <div role="status" className="rounded-2xl border border-line bg-white px-4 py-3 text-sm text-ink-strong">
          {t("ev.createForDraft")}
        </div>
      )}

      {bannerNote && (
        <div className="rounded-2xl border border-emerald/25 bg-emerald-soft px-4 py-3 text-sm font-medium text-emerald-strong">
          {bannerNote}
        </div>
      )}

      {queued.length > 0 && (
        <div role="status" className="space-y-2 rounded-2xl border border-line bg-white px-4 py-3 text-sm text-ink-strong">
          <p className="font-semibold">
            {t("ev.waiting", { n: queued.filter((q) => !q.refused).length })}
          </p>
          <p className="text-ink-muted">{t("ev.waitingHint")}</p>
          {queued
            .filter((q) => q.refused)
            .map((q) => (
              <div key={q.itemId} className="flex flex-wrap items-center justify-between gap-2">
                <span>{t("ev.refused", { reason: q.refused ?? "" })}</span>
                <Button variant="secondary" size="sm" onClick={() => void discardOutboxEntry(q.itemId)}>
                  {t("ev.discard")}
                </Button>
              </div>
            ))}
        </div>
      )}

      {chainStatus && (
        <div className="rounded-2xl border border-line bg-cream-light px-4 py-3 text-xs font-medium text-ink-strong">
          {t(chainStatus.key, chainStatus.vars)}
        </div>
      )}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <input
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder={t("ev.searchPlaceholder")}
          aria-label={t("ev.searchLabel")}
          className="h-12 w-full rounded-xl border border-line-strong bg-white px-4 text-base text-ink-strong placeholder:text-ink-faint focus:border-emerald focus:outline-none sm:flex-1"
        />
        <select
          aria-label={t("ev.filterSeverity")}
          value={severityFilter}
          onChange={(e) =>
            setSeverityFilter(e.target.value as "all" | Severity)
          }
          className="h-12 rounded-xl border border-line-strong bg-white px-3.5 text-base text-ink-strong"
        >
          <option value="all">{t("ev.allSeverities")}</option>
          {SEVERITY_OPTIONS.map((s) => (
            <option key={s} value={s}>
              {t(`ev.sev.${s}`)}
            </option>
          ))}
        </select>
      </div>

      {filteredCases.length === 0 && (
        <Card>
          <p className="text-base font-semibold text-ink-strong">
            {cases.length === 0 ? t("ev.noCasesTitle") : t("ev.noMatchTitle")}
          </p>
          <p className="mt-1 text-sm text-ink-muted">
            {cases.length === 0
              ? t("ev.noCasesBody")
              : t("ev.noMatchBody")}
          </p>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        {filteredCases.map((item) => (
          <CaseCard
            key={item.id}
            item={item}
            onSelect={setSelectedCaseId}
            onExportPdf={() => setExportCase(item)}
            onShareWithAdvocate={(id) => setShareModalCaseId(id)}
            onDelete={handleDeleteCase}
          />
        ))}
      </div>

      {selectedCaseId && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-ink-strong">
              {t("ev.itemsInCase", { code: selectedCaseId.slice(0, 8) })}
            </h2>
            <Button
              variant="primary"
              size="sm"
              onClick={() => setNewItemOpen(true)}
            >
              {t("ev.addItem")}
            </Button>
          </div>

          <div className="grid gap-2 rounded-2xl border border-line bg-cream-light p-3 sm:grid-cols-2 lg:grid-cols-4">
            <select
              aria-label={t("ev.filterType")}
              value={filters.category}
              onChange={(e) => setFilters((f) => ({ ...f, category: e.target.value as ItemFilters["category"] }))}
              className="h-11 rounded-xl border border-line-strong bg-white px-3 text-base text-ink-strong"
            >
              <option value="">{t("ev.allTypes")}</option>
              {CATEGORY_OPTIONS.map((v) => (
                <option key={v} value={v}>
                  {t(`ev.catName.${v}`)}
                </option>
              ))}
            </select>
            <select
              aria-label={t("ev.filterItemSeverity")}
              value={filters.severity}
              onChange={(e) => setFilters((f) => ({ ...f, severity: e.target.value as ItemFilters["severity"] }))}
              className="h-11 rounded-xl border border-line-strong bg-white px-3 text-base text-ink-strong"
            >
              <option value="">{t("ev.allSeverities")}</option>
              {SEVERITY_OPTIONS.map((s) => (
                <option key={s} value={s}>
                  {t(`ev.sev.${s}`)}
                </option>
              ))}
            </select>
            <label className="flex items-center gap-2 text-sm text-ink-muted">
              {t("ev.from")}
              <input
                type="date"
                aria-label={t("ev.fromDate")}
                value={filters.since}
                onChange={(e) => setFilters((f) => ({ ...f, since: e.target.value }))}
                className="h-11 flex-1 rounded-xl border border-line-strong bg-white px-3 text-base text-ink-strong"
              />
            </label>
            <label className="flex items-center gap-2 text-sm text-ink-muted">
              {t("ev.to")}
              <input
                type="date"
                aria-label={t("ev.toDate")}
                value={filters.until}
                onChange={(e) => setFilters((f) => ({ ...f, until: e.target.value }))}
                className="h-11 flex-1 rounded-xl border border-line-strong bg-white px-3 text-base text-ink-strong"
              />
            </label>
            <form onSubmit={handleSenderSearch} className="flex gap-2 sm:col-span-2 lg:col-span-4">
              <input
                value={senderQuery}
                onChange={(e) => setSenderQuery(e.target.value)}
                aria-label={t("ev.senderLabel")}
                placeholder={t("ev.senderPlaceholder")}
                className="h-11 flex-1 rounded-xl border border-line-strong bg-white px-3 text-base text-ink-strong"
              />
              <Button type="submit" variant="secondary" size="sm">
                {t("ev.find")}
              </Button>
              {(filters !== NO_FILTERS || senderQuery) && (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    setFilters(NO_FILTERS);
                    setSenderQuery("");
                  }}
                >
                  {t("ev.clear")}
                </Button>
              )}
            </form>
          </div>

          {items.length === 0 ? (
            <Card>
              <p className="text-sm text-ink-muted">
                {filters === NO_FILTERS
                  ? t("ev.noItems")
                  : t("ev.noItemsMatch")}
              </p>
            </Card>
          ) : (
            items.map((ev) => (
              <BlurredItem
                key={ev.id}
                item={ev}
                onRevealDecrypt={handleRevealDecrypt}
                onReadForMe={packs ? handleReadForMe : undefined}
                onDelete={handleDeleteItem}
              />
            ))
          )}

          <div className="grid gap-4 lg:grid-cols-2">
            <CaseNotes key={selectedCaseId} caseId={selectedCaseId} keys={unlockedKeys} append={notesAppend} />
            {packs && (
              <CaseFacts
                key={`facts-${selectedCaseId}`}
                own={packs.own}
                en={packs.en}
                collect={collectCaseFacts}
                onAddToNotes={(text) => setNotesAppend((prev) => ({ id: (prev?.id ?? 0) + 1, text }))}
              />
            )}
          </div>
          {packs && <EvidenceChecklist own={packs.own} en={packs.en} />}
        </div>
      )}

      <SharedCasesPanel keys={unlockedKeys} refreshKey={shareRefreshKey} />

      <Modal
        open={newCaseOpen}
        onClose={() => setNewCaseOpen(false)}
        title={t("ev.newCase")}
      >
        <form onSubmit={handleCreateCase} className="space-y-4">
          <Input
            label={t("ev.caseTitleLabel")}
            value={newCaseTitle}
            onChange={(e) => setNewCaseTitle(e.target.value)}
            placeholder={t("ev.caseTitlePlaceholder")}
            required
          />
          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="secondary"
              onClick={() => setNewCaseOpen(false)}
            >
              {t("panic.cancel")}
            </Button>
            <Button type="submit" variant="primary" disabled={busy}>
              {t("ev.createCase")}
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={newItemOpen || draftOpen}
        onClose={() => {
          setNewItemOpen(false);
          dropDraft();
        }}
        title={t("ev.sealTitle")}
      >
        <form onSubmit={handleAddEncryptedItem} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block space-y-1 text-xs font-semibold text-ink-strong">
              <span>{t("ev.category")}</span>
              <select
                value={itemCategory}
                onChange={(e) => setItemCategory(e.target.value as CaseCategory)}
                className="h-10 w-full rounded-xl border border-line-strong bg-cream-light px-3 text-sm"
              >
                {CATEGORY_OPTIONS.map((v) => (
                  <option key={v} value={v}>
                    {t(`ev.catName.${v}`)}
                  </option>
                ))}
              </select>
            </label>
            <label className="block space-y-1 text-xs font-semibold text-ink-strong">
              <span>{t("ev.severity")}</span>
              <select
                value={itemSeverity}
                onChange={(e) => setItemSeverity(e.target.value as Severity)}
                className="h-10 w-full rounded-xl border border-line-strong bg-cream-light px-3 text-sm"
              >
                {SEVERITY_OPTIONS.map((s) => (
                  <option key={s} value={s}>
                    {t(`ev.sev.${s}`)}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <Input
            label={t("ev.senderField")}
            value={itemSender}
            onChange={(e) => setItemSender(e.target.value)}
            placeholder={t("ev.senderFieldPlaceholder")}
          />

          <label className="block space-y-1 text-xs font-semibold text-ink-strong">
            <span className="flex items-center justify-between gap-2">
              {t("ev.textLabel")}
              <button
                type="button"
                onClick={handlePaste}
                className="min-h-9 rounded-lg border border-line-strong bg-white px-3 text-sm font-semibold text-ink-strong"
              >
                {t("ev.paste")}
              </button>
            </span>
            <textarea
              rows={4}
              value={itemBody}
              onChange={(e) => setItemBody(e.target.value)}
              placeholder={t("ev.textPlaceholder")}
              className="w-full rounded-xl border border-line-strong bg-cream-light p-3 text-sm font-normal"
            />
          </label>

          <Input
            label={t("ev.fileLabel")}
            type="file"
            accept="image/*,text/plain,application/pdf"
            onChange={(e) => setItemFile(e.target.files?.[0] ?? null)}
          />

          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="secondary"
              onClick={() => setNewItemOpen(false)}
            >
              {t("panic.cancel")}
            </Button>
            <Button type="submit" variant="primary" disabled={busy}>
              {busy ? t("ev.sealing") : t("ev.encryptUpload")}
            </Button>
          </div>
        </form>
      </Modal>

      <ShareAdvocateModal
        open={Boolean(shareModalCaseId)}
        caseItem={cases.find((c) => c.id === shareModalCaseId) ?? null}
        keys={unlockedKeys}
        onClose={() => setShareModalCaseId(null)}
        onShared={(s) => {
          setShareRefreshKey((k) => k + 1);
          setBannerNote(t("ev.sharedWith", { org: s.org.name, code: s.case_code }));
        }}
      />

      <ExportPackModal
        open={Boolean(exportCase)}
        caseItem={exportCase}
        keys={unlockedKeys}
        onClose={() => setExportCase(null)}
        onExported={(msg) => setBannerNote(msg)}
      />
    </div>
  );
}
