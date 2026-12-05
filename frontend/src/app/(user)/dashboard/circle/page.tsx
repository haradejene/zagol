"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Input } from "@/components/ui";
import { useAuth } from "@/hooks/useAuth";
import { useLocale } from "@/hooks/useLocale";
import {
  downloadTakeoverBlob,
  grantTakeover,
  inviteCircleContact,
  listCaseItems,
  listCircleContacts,
  listTakeoverItems,
  putMembershipPublicKey,
  revokeCircleContact,
  revokeTakeover,
  runDangerProtocol,
  sendCircleAlert,
} from "@/lib/api";
import {
  getUnlockedVaultKeys,
  rewrapItemKeyForRecipient,
  toB64u,
  unsealVaultItem,
  type UnlockedVaultKeys,
} from "@/lib/crypto";
import { listOwnCases } from "@/lib/vault/ownCases";
import type {
  AlertOut,
  CaseOut,
  ContactOut,
  DangerProtocolOut,
  InviteOut,
  ItemOut,
  TakeoverItemOut,
} from "@/types";

async function readBrowserLocation(): Promise<{ lat: number; lon: number } | undefined> {
  if (typeof navigator === "undefined" || !navigator.geolocation) return undefined;
  return new Promise((resolve) => {
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({ lat: pos.coords.latitude, lon: pos.coords.longitude }),
      () => resolve(undefined),
      { timeout: 5000 },
    );
  });
}

export default function TrustedCirclePage() {
  const { session } = useAuth();
  const { locale, t } = useLocale();
  const [keys, setKeys] = useState<UnlockedVaultKeys | null>(null);

  const [contacts, setContacts] = useState<ContactOut[]>([]);
  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Invite state
  const [channel, setChannel] = useState<"telegram" | "phone">("telegram");
  const [phone, setPhone] = useState("");
  const [alias, setAlias] = useState("");
  const [inviteOut, setInviteOut] = useState<InviteOut | null>(null);

  // Alert & Danger Protocol state
  const [shareLocation, setShareLocation] = useState(false);
  const [lastAlert, setLastAlert] = useState<AlertOut | null>(null);
  const [dangerText, setDangerText] = useState("");
  const [protocolOut, setProtocolOut] = useState<DangerProtocolOut | null>(null);

  // Take-over Grant state
  const [ownCases, setOwnCases] = useState<Array<{ raw: CaseOut; title: string }>>([]);
  const [selectedCaseId, setSelectedCaseId] = useState("");
  const [caseItems, setCaseItems] = useState<ItemOut[]>([]);
  const [selectedItemIds, setSelectedItemIds] = useState<Set<string>>(new Set());
  const [grantContactId, setGrantContactId] = useState("");
  const [recipientPk, setRecipientPk] = useState("");

  // Contact Take-over View state
  const [myPublicKey, setMyPublicKey] = useState("");
  const [membershipId, setMembershipId] = useState("");
  const [ownerIdInput, setOwnerIdInput] = useState("");
  const [takeoverItems, setTakeoverItems] = useState<TakeoverItemOut[]>([]);
  const [decryptedByItem, setDecryptedByItem] = useState<Record<string, string>>({});

  const refreshContacts = useCallback(async () => {
    try {
      const rows = await listCircleContacts();
      setContacts(rows);
    } catch {
      // Unreachable or not signed in
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.resolve().then(async () => {
      if (!active) return;
      await refreshContacts();
      const k = getUnlockedVaultKeys(session?.userId);
      if (!active || !k) return;
      setKeys(k);
      const pk = await toB64u(k.publicKey);
      if (active) setMyPublicKey(pk);
      const cases = await listOwnCases(k).catch(() => []);
      if (!active) return;
      setOwnCases(cases);
      if (cases.length > 0) setSelectedCaseId(cases[0].raw.id);
    });
    return () => {
      active = false;
    };
  }, [session?.userId, refreshContacts]);

  useEffect(() => {
    if (!selectedCaseId) return;
    let active = true;
    Promise.resolve()
      .then(() => listCaseItems(selectedCaseId))
      .then((rows) => {
        if (!active) return;
        setCaseItems(rows);
        setSelectedItemIds(new Set());
      })
      .catch(() => {
        if (active) setCaseItems([]);
      });
    return () => {
      active = false;
    };
  }, [selectedCaseId]);

  async function handleInvite(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setInviteOut(null);
    try {
      const res = await inviteCircleContact({
        channel,
        phone: channel === "phone" ? phone.trim() : null,
        alias: alias.trim() || null,
      });
      setInviteOut(res);
      setPhone("");
      setAlias("");
      await refreshContacts();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("circle.inviteFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleRevokeContact(contactId: string) {
    setBusy(true);
    setError(null);
    try {
      await revokeCircleContact(contactId);
      setContacts((prev) => prev.filter((c) => c.id !== contactId));
      setBanner(t("circle.contactRemoved"));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("circle.removeFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleHelpAlert() {
    setBusy(true);
    setError(null);
    try {
      const loc = shareLocation ? await readBrowserLocation() : undefined;
      const out = await sendCircleAlert({
        share_location: Boolean(loc),
        location: loc ?? null,
        lang: locale,
      });
      setLastAlert(out);
      setBanner(t("circle.alertSent", { count: out.recipients }));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("circle.alertFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDangerProtocol(sendAlertNow: boolean) {
    setBusy(true);
    setError(null);
    try {
      const loc = sendAlertNow && shareLocation ? await readBrowserLocation() : undefined;
      const out = await runDangerProtocol({
        text: dangerText.trim() || null,
        share_location: Boolean(loc),
        location: loc ?? null,
        send_alert: sendAlertNow,
        lang: locale,
      });
      setProtocolOut(out);
      if (out.alert) {
        setLastAlert(out.alert);
        setBanner(t("circle.alertSent", { count: out.alert.recipients }));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t("circle.protocolFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleGrantTakeover(e: React.FormEvent) {
    e.preventDefault();
    if (!keys || !grantContactId || !recipientPk.trim() || selectedItemIds.size === 0) return;
    setBusy(true);
    setError(null);
    try {
      const itemsToGrant = caseItems.filter(
        (i) => selectedItemIds.has(i.id) && i.wrapped_item_key,
      );
      const payloadItems = [];
      for (const item of itemsToGrant) {
        const rewrapped = await rewrapItemKeyForRecipient(
          item.wrapped_item_key!,
          keys,
          recipientPk.trim(),
        );
        payloadItems.push({ item_id: item.id, wrapped_item_key: rewrapped });
      }
      const res = await grantTakeover({
        contact_id: grantContactId,
        items: payloadItems,
      });
      setBanner(t("circle.grantSuccess", { count: res.items }));
      await refreshContacts();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("circle.grantFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleRevokeAllTakeover(contactId: string) {
    setBusy(true);
    setError(null);
    try {
      await revokeTakeover({ contact_id: contactId });
      setBanner(t("circle.revokeTakeoverSuccess"));
      await refreshContacts();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("circle.revokeFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleRegisterMyKey(e: React.FormEvent) {
    e.preventDefault();
    if (!membershipId.trim() || !myPublicKey) return;
    setBusy(true);
    setError(null);
    try {
      await putMembershipPublicKey(membershipId.trim(), { public_key: myPublicKey });
      setBanner(t("circle.publicKeySaved"));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("circle.publicKeyFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleLoadTakeoverItems(e: React.FormEvent) {
    e.preventDefault();
    if (!ownerIdInput.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const rows = await listTakeoverItems(ownerIdInput.trim());
      setTakeoverItems(rows);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("circle.takeoverLoadFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDecryptTakeoverItem(item: TakeoverItemOut) {
    if (!keys || !ownerIdInput.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const ct = await downloadTakeoverBlob(ownerIdInput.trim(), item.item_id);
      const plain = await unsealVaultItem({
        caseId: item.case_id,
        itemId: item.item_id,
        keys,
        wrappedItemKeyB64u: item.wrapped_item_key,
        ciphertext: ct,
        expectedItemHash: item.item_hash,
        senderCtB64u: item.sender_ct,
      });
      setDecryptedByItem((prev) => ({
        ...prev,
        [item.item_id]:
          plain.contentText ??
          `[Attachment: ${plain.mime}, ${plain.contentBytes.byteLength} bytes]`,
      }));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("circle.decryptFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("circle.title")}
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">
          {t("circle.subtitle")}
        </p>
      </div>

      {banner && (
        <div role="status" className="rounded-2xl border border-emerald/25 bg-emerald-soft px-4 py-3 text-sm font-medium text-emerald-strong">
          {banner}
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-2xl border border-danger/30 bg-danger-soft px-4 py-3 text-sm font-medium text-danger">
          {error}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card className="space-y-4 border-danger/30 bg-danger-soft/30">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg font-bold text-ink-strong">{t("circle.helpTitle")}</h2>
            {lastAlert && (
              <Badge tone="emerald">
                {t("circle.recipientsBadge", { count: lastAlert.recipients })}
              </Badge>
            )}
          </div>
          <p className="text-sm text-ink-muted">{t("circle.helpHint")}</p>

          <label className="flex min-h-11 cursor-pointer items-center gap-3 rounded-xl border border-line bg-white px-3.5 py-2">
            <input
              type="checkbox"
              checked={shareLocation}
              onChange={(e) => setShareLocation(e.target.checked)}
              className="h-5 w-5 accent-emerald"
            />
            <span className="text-sm text-ink-strong">{t("circle.shareLocationLabel")}</span>
          </label>

          <Button
            type="button"
            variant="danger"
            disabled={busy}
            onClick={() => void handleHelpAlert()}
          >
            {t("circle.helpBtn")}
          </Button>
        </Card>

        <Card className="space-y-4">
          <h2 className="text-lg font-bold text-ink-strong">{t("circle.protocolTitle")}</h2>
          <p className="text-sm text-ink-muted">{t("circle.protocolHint")}</p>
          <textarea
            rows={3}
            value={dangerText}
            onChange={(e) => setDangerText(e.target.value)}
            placeholder={t("circle.protocolPlaceholder")}
            className="w-full rounded-xl border border-line-strong bg-cream-light p-3 text-sm text-ink-strong"
          />
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              variant="primary"
              disabled={busy}
              onClick={() => void handleDangerProtocol(false)}
            >
              {t("circle.assessBtn")}
            </Button>
            {protocolOut?.suggest_circle_alert && (
              <Button
                type="button"
                variant="danger"
                disabled={busy}
                onClick={() => void handleDangerProtocol(true)}
              >
                {t("circle.sendProtocolAlertBtn")}
              </Button>
            )}
          </div>

          {protocolOut && (
            <div className="space-y-2 rounded-xl border border-line bg-cream-light p-3.5 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-ink-strong">
                  {protocolOut.protocol.title || t("circle.protocolResultTitle")}
                </span>
                {protocolOut.level && (
                  <Badge tone={protocolOut.level === "urgent" ? "danger" : "emerald"}>
                    {protocolOut.level}
                  </Badge>
                )}
              </div>
              <p className="text-ink-strong">{protocolOut.protocol.danger_protocol}</p>
              <p className="text-ink-muted">{protocolOut.protocol.trusted_person}</p>
              {protocolOut.protocol.self_harm_support && (
                <p className="text-ink-strong">{protocolOut.protocol.self_harm_support}</p>
              )}
              <p className="text-xs font-medium text-ink-strong">
                {protocolOut.protocol.helplines}
              </p>
              <p className="text-xs text-ink-muted">{t("circle.neverAutoSent")}</p>
            </div>
          )}
        </Card>
      </div>

      <Card className="space-y-4">
        <h2 className="text-base font-semibold text-ink-strong">
          {t("circle.contactsTitle")} ({contacts.length}/5)
        </h2>

        {contacts.length === 0 ? (
          <p className="text-sm text-ink-muted">{t("circle.contactsEmpty")}</p>
        ) : (
          <ul className="space-y-2">
            {contacts.map((c) => (
              <li
                key={c.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-cream-light px-3.5 py-2.5"
              >
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold capitalize text-ink-strong">
                      {c.channel}
                    </span>
                    <Badge tone={c.state === "accepted" ? "emerald" : "cream"}>
                      {c.state}
                    </Badge>
                    {c.can_take_over && <Badge tone="pink">{t("circle.takeoverReady")}</Badge>}
                  </div>
                  <p className="text-xs text-ink-muted">
                    {t("circle.takeoverCount", { count: c.takeover_items })} ·{" "}
                    {new Date(c.created_at).toLocaleDateString()}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  {c.takeover_items > 0 && (
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      disabled={busy}
                      onClick={() => void handleRevokeAllTakeover(c.id)}
                    >
                      {t("circle.revokeTakeoverBtn")}
                    </Button>
                  )}
                  <Button
                    type="button"
                    variant="danger"
                    size="sm"
                    disabled={busy}
                    onClick={() => void handleRevokeContact(c.id)}
                  >
                    {t("circle.removeBtn")}
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}

        <form onSubmit={handleInvite} className="space-y-3 border-t border-line pt-4">
          <h3 className="text-sm font-semibold text-ink-strong">{t("circle.inviteTitle")}</h3>
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="block space-y-1 text-sm font-medium text-ink-strong">
              <span>{t("circle.channelLabel")}</span>
              <select
                value={channel}
                onChange={(e) => setChannel(e.target.value as "telegram" | "phone")}
                className="h-12 w-full rounded-xl border border-line-strong bg-white px-3 text-base"
              >
                <option value="telegram">Telegram</option>
                <option value="phone">{t("circle.phoneSms")}</option>
              </select>
            </label>
            {channel === "phone" && (
              <Input
                label={t("circle.phoneLabel")}
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="+251911000000"
                required
              />
            )}
            <Input
              label={t("circle.aliasLabel")}
              value={alias}
              onChange={(e) => setAlias(e.target.value)}
              placeholder={t("circle.aliasPlaceholder")}
            />
          </div>
          <Button type="submit" variant="primary" disabled={busy}>
            {t("circle.inviteBtn")}
          </Button>
        </form>

        {inviteOut && (
          <div className="space-y-2 rounded-2xl border border-emerald/30 bg-emerald-soft/50 p-4 text-sm">
            <p className="font-semibold text-emerald-strong">{t("circle.inviteCreated")}</p>
            <p className="text-ink-strong">{inviteOut.instructions}</p>
            <p className="font-mono text-xs break-all text-ink-strong">
              Token: {inviteOut.invite_token}
            </p>
            {inviteOut.telegram_link && (
              <p className="font-mono text-xs break-all text-emerald-strong">
                {inviteOut.telegram_link}
              </p>
            )}
            {inviteOut.channel === "phone" && (
              <p className="font-mono text-xs break-all text-emerald-strong">
                /circle/accept?token={inviteOut.invite_token}
              </p>
            )}
          </div>
        )}
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card className="space-y-4">
          <h2 className="text-base font-semibold text-ink-strong">
            {t("circle.grantTitle")}
          </h2>
          <p className="text-sm text-ink-muted">{t("circle.grantHint")}</p>
          <form onSubmit={handleGrantTakeover} className="space-y-3">
            <label className="block space-y-1 text-sm font-medium text-ink-strong">
              <span>{t("circle.selectContactLabel")}</span>
              <select
                value={grantContactId}
                onChange={(e) => setGrantContactId(e.target.value)}
                className="h-11 w-full rounded-xl border border-line-strong bg-white px-3 text-base"
              >
                <option value="">—</option>
                {contacts
                  .filter((c) => c.can_take_over)
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.channel} ({c.id.slice(0, 8)})
                    </option>
                  ))}
              </select>
            </label>

            <Input
              label={t("circle.recipientPkLabel")}
              value={recipientPk}
              onChange={(e) => setRecipientPk(e.target.value)}
              placeholder="base64url X25519 public key"
            />

            <label className="block space-y-1 text-sm font-medium text-ink-strong">
              <span>{t("circle.selectCaseLabel")}</span>
              <select
                value={selectedCaseId}
                onChange={(e) => setSelectedCaseId(e.target.value)}
                className="h-11 w-full rounded-xl border border-line-strong bg-white px-3 text-base"
              >
                {ownCases.map((c) => (
                  <option key={c.raw.id} value={c.raw.id}>
                    {c.title}
                  </option>
                ))}
              </select>
            </label>

            {caseItems.length > 0 && (
              <ul className="max-h-40 space-y-1.5 overflow-y-auto rounded-xl border border-line bg-cream-light p-2.5">
                {caseItems.map((it) => (
                  <li key={it.id}>
                    <label className="flex min-h-10 cursor-pointer items-center gap-2 text-xs text-ink-strong">
                      <input
                        type="checkbox"
                        checked={selectedItemIds.has(it.id)}
                        onChange={() =>
                          setSelectedItemIds((prev) => {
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
            )}

            <Button
              type="submit"
              variant="primary"
              disabled={busy || !grantContactId || !recipientPk.trim() || selectedItemIds.size === 0}
            >
              {t("circle.grantBtn")}
            </Button>
          </form>
        </Card>

        <Card className="space-y-4">
          <h2 className="text-base font-semibold text-ink-strong">
            {t("circle.viewTakeoverTitle")}
          </h2>
          {myPublicKey && (
            <p className="rounded-xl border border-line bg-cream-light p-2.5 font-mono text-xs break-all text-ink-strong">
              {t("circle.myPkLabel")}: {myPublicKey}
            </p>
          )}

          <form onSubmit={handleRegisterMyKey} className="flex flex-wrap items-end gap-2">
            <div className="min-w-[180px] flex-1">
              <Input
                label={t("circle.membershipIdLabel")}
                value={membershipId}
                onChange={(e) => setMembershipId(e.target.value)}
                placeholder="contact_id UUID"
              />
            </div>
            <Button type="submit" variant="secondary" disabled={busy || !membershipId.trim()}>
              {t("circle.registerPkBtn")}
            </Button>
          </form>

          <form onSubmit={handleLoadTakeoverItems} className="flex flex-wrap items-end gap-2 border-t border-line pt-3">
            <div className="min-w-[180px] flex-1">
              <Input
                label={t("circle.ownerIdLabel")}
                value={ownerIdInput}
                onChange={(e) => setOwnerIdInput(e.target.value)}
                placeholder="owner user UUID"
              />
            </div>
            <Button type="submit" variant="primary" disabled={busy || !ownerIdInput.trim()}>
              {t("circle.loadTakeoverBtn")}
            </Button>
          </form>

          {takeoverItems.length > 0 && (
            <ul className="space-y-2">
              {takeoverItems.map((it) => (
                <li key={it.item_id} className="space-y-2 rounded-xl border border-line bg-cream-light p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-ink-strong">
                      #{it.seq} · {it.category} · {it.severity}
                    </span>
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      disabled={busy || !keys}
                      onClick={() => void handleDecryptTakeoverItem(it)}
                    >
                      {t("circle.decryptBtn")}
                    </Button>
                  </div>
                  {decryptedByItem[it.item_id] && (
                    <p className="rounded-lg bg-white p-2 text-xs text-ink-strong">
                      {decryptedByItem[it.item_id]}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
