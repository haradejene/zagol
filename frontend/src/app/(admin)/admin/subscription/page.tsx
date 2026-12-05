"use client";

import { useCallback, useEffect, useState } from "react";
import { AdminOrgBar } from "@/components/admin/AdminOrgBar";
import { useAdminOrg } from "@/components/admin/AdminOrgContext";
import { Badge, Button, Card, Input } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import {
  activateOrgPlan,
  addOrgMember,
  createSuperOrg,
  getOrgSubscription,
  listOrgAudit,
  listOrgMembers,
  removeOrgMember,
  suspendOrgPlan,
} from "@/lib/api";
import type { AuditOut, MemberOut, SubscriptionOut } from "@/types";

export default function AdminSubscriptionPage() {
  const { orgId, setOrgId } = useAdminOrg();
  const { t } = useLocale();
  const [sub, setSub] = useState<SubscriptionOut | null>(null);
  const [members, setMembers] = useState<MemberOut[]>([]);
  const [audit, setAudit] = useState<AuditOut[]>([]);
  const [newMemberUserId, setNewMemberUserId] = useState("");
  const [newMemberRole, setNewMemberRole] = useState<"advocate" | "manager">("advocate");
  const [newOrgName, setNewOrgName] = useState("");
  const [planName, setPlanName] = useState("pro");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    if (!orgId.trim()) return;
    setError(null);
    try {
      const [s, m, a] = await Promise.all([
        getOrgSubscription(orgId.trim()),
        listOrgMembers(orgId.trim()),
        listOrgAudit(orgId.trim(), 25),
      ]);
      setSub(s);
      setMembers(m);
      setAudit(a);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.orgLoadFailed"));
    }
  }, [orgId, t]);

  useEffect(() => {
    let active = true;
    Promise.resolve().then(() => {
      if (active) void loadAll();
    });
    return () => {
      active = false;
    };
  }, [loadAll]);

  async function handleAddMember(e: React.FormEvent) {
    e.preventDefault();
    if (!orgId.trim() || !newMemberUserId.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await addOrgMember(orgId.trim(), {
        user_id: newMemberUserId.trim(),
        role: newMemberRole,
      });
      setNewMemberUserId("");
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.addMemberFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateOrg(e: React.FormEvent) {
    e.preventDefault();
    if (!newOrgName.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const created = await createSuperOrg({ name: newOrgName.trim() });
      setOrgId(created.id);
      setNewOrgName("");
      setNote(t("adm.orgCreated", { name: created.name, id: created.id }));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("adm.orgCreateFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("adm.subTitle")}
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">
          {t("adm.subSubtitle")}
        </p>
      </div>

      <AdminOrgBar />

      {note && <div role="status" className="rounded-xl bg-emerald-soft px-4 py-3 text-sm text-emerald-strong">{note}</div>}
      {error && <div role="alert" className="rounded-xl bg-danger-soft px-4 py-3 text-sm text-danger">{error}</div>}

      {sub && (
        <Card className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-ink-strong">{t("adm.plan", { plan: sub.plan })}</h2>
            <Badge tone={sub.active ? "emerald" : "danger"}>{sub.status}</Badge>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {sub.features.map((f) => (
              <Badge key={f} tone="cream">{f}</Badge>
            ))}
          </div>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card className="space-y-3">
          <h2 className="text-base font-semibold text-ink-strong">{t("adm.members", { n: members.length })}</h2>
          <ul className="space-y-2">
            {members.map((m) => (
              <li key={m.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-cream-light px-3 py-2 text-xs">
                <span className="font-mono text-ink-strong">
                  {m.user_id.slice(0, 8)} · {m.role} · {m.has_public_key ? t("adm.keySet") : t("adm.noKeyShort")}
                </span>
                <Button
                  type="button"
                  variant="danger"
                  size="sm"
                  disabled={busy}
                  onClick={() => void removeOrgMember(orgId.trim(), m.id).then(loadAll)}
                >
                  {t("adm.remove")}
                </Button>
              </li>
            ))}
          </ul>
          <form onSubmit={handleAddMember} className="flex flex-wrap items-end gap-2 pt-2">
            <div className="min-w-[160px] flex-1">
              <Input
                label={t("adm.userUuid")}
                value={newMemberUserId}
                onChange={(e) => setNewMemberUserId(e.target.value)}
                placeholder={t("adm.userUuid")}
              />
            </div>
            <select
              value={newMemberRole}
              onChange={(e) => setNewMemberRole(e.target.value as "advocate" | "manager")}
              className="h-12 rounded-xl border border-line-strong bg-white px-3 text-sm"
            >
              <option value="advocate">{t("adm.role.advocate")}</option>
              <option value="manager">{t("adm.role.manager")}</option>
            </select>
            <Button type="submit" variant="primary" size="sm" disabled={busy || !newMemberUserId.trim()}>
              {t("adm.add")}
            </Button>
          </form>
        </Card>

        <Card className="space-y-3">
          <h2 className="text-base font-semibold text-ink-strong">{t("adm.superControls")}</h2>
          <form onSubmit={handleCreateOrg} className="flex items-end gap-2">
            <div className="flex-1">
              <Input
                label={t("adm.newOrgName")}
                value={newOrgName}
                onChange={(e) => setNewOrgName(e.target.value)}
                placeholder={t("adm.orgNamePlaceholder")}
              />
            </div>
            <Button type="submit" variant="primary" size="sm" disabled={busy || !newOrgName.trim()}>
              {t("adm.createOrg")}
            </Button>
          </form>
          {orgId.trim() && (
            <div className="flex flex-wrap items-end gap-2 border-t border-line pt-3">
              <select
                value={planName}
                onChange={(e) => setPlanName(e.target.value)}
                className="h-10 rounded-xl border border-line-strong bg-white px-3 text-sm"
              >
                <option value="free">free</option>
                <option value="standard">standard</option>
                <option value="pro">pro</option>
              </select>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={busy}
                onClick={() => void activateOrgPlan(orgId.trim(), { plan: planName, months: 1 }).then(loadAll)}
              >
                {t("adm.activatePlan")}
              </Button>
              <Button
                type="button"
                variant="danger"
                size="sm"
                disabled={busy}
                onClick={() => void suspendOrgPlan(orgId.trim()).then(loadAll)}
              >
                {t("adm.suspendPlan")}
              </Button>
            </div>
          )}
        </Card>
      </div>

      <Card className="space-y-3">
        <h2 className="text-base font-semibold text-ink-strong">{t("adm.auditLog", { n: audit.length })}</h2>
        <ul className="max-h-60 space-y-1.5 overflow-y-auto text-xs">
          {audit.map((a) => (
            <li key={a.id} className="rounded-lg bg-cream-light px-3 py-2 text-ink-strong">
              <strong>{a.action}</strong> · {a.actor_kind} · {a.target_kind ?? "—"} ·{" "}
              {new Date(a.at).toLocaleString()}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
