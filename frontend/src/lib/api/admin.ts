import type {
  ActionsOut,
  AdminCaseOut,
  AdminReferralOut,
  AuditOut,
  InboxEntry,
  MemberIn,
  MemberOut,
  MessageIn,
  MfaEnrollOut,
  MfaVerifyIn,
  MfaVerifyOut,
  NoteIn,
  NoteOut,
  Posted,
  PublicKeyIn,
  ReferIn,
  ReferralServiceOut,
  ReportOut,
  StatusIn,
  SubscriptionOut,
  SummaryOut,
  ThreadOut,
  TranslateOut,
  TriageOut,
  TriageSaveIn,
} from "@/types";
import { apiBlob, apiRequest } from "./client";

// ---------------------------------------------------------------- MFA
export async function enrollAdminMfa(): Promise<MfaEnrollOut> {
  return apiRequest<MfaEnrollOut>("/admin/mfa/enroll", { method: "POST" });
}

export async function verifyAdminMfa(payload: MfaVerifyIn): Promise<MfaVerifyOut> {
  return apiRequest<MfaVerifyOut>("/admin/mfa/verify", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------- Members & Key
export async function listOrgMembers(orgId: string): Promise<MemberOut[]> {
  return apiRequest<MemberOut[]>(`/admin/orgs/${orgId}/members`);
}

export async function addOrgMember(orgId: string, payload: MemberIn): Promise<MemberOut> {
  return apiRequest<MemberOut>(`/admin/orgs/${orgId}/members`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function removeOrgMember(orgId: string, memberId: string): Promise<void> {
  return apiRequest<void>(`/admin/orgs/${orgId}/members/${memberId}`, { method: "DELETE" });
}

export async function setMyOrgPublicKey(
  orgId: string,
  payload: PublicKeyIn,
): Promise<MemberOut> {
  return apiRequest<MemberOut>(`/admin/orgs/${orgId}/members/me/public-key`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------- Subscription & Audit
export async function getOrgSubscription(orgId: string): Promise<SubscriptionOut> {
  return apiRequest<SubscriptionOut>(`/admin/orgs/${orgId}/subscription`);
}

export async function listOrgAudit(orgId: string, limit = 50): Promise<AuditOut[]> {
  return apiRequest<AuditOut[]>(`/admin/orgs/${orgId}/audit?limit=${limit}`);
}

// ---------------------------------------------------------------- Inbox & Cases
export async function listOrgInbox(orgId: string): Promise<InboxEntry[]> {
  return apiRequest<InboxEntry[]>(`/admin/orgs/${orgId}/inbox`);
}

export async function getOrgCase(orgId: string, caseId: string): Promise<AdminCaseOut> {
  return apiRequest<AdminCaseOut>(`/admin/orgs/${orgId}/cases/${caseId}`);
}

export async function downloadOrgItemBlob(
  orgId: string,
  caseId: string,
  itemId: string,
): Promise<Uint8Array> {
  return apiBlob(`/admin/orgs/${orgId}/cases/${caseId}/items/${itemId}/blob`);
}

export async function updateOrgCaseStatus(
  orgId: string,
  caseId: string,
  payload: StatusIn,
): Promise<AdminCaseOut> {
  return apiRequest<AdminCaseOut>(`/admin/orgs/${orgId}/cases/${caseId}/status`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function updateOrgCaseTriage(
  orgId: string,
  caseId: string,
  payload: TriageSaveIn,
): Promise<AdminCaseOut> {
  return apiRequest<AdminCaseOut>(`/admin/orgs/${orgId}/cases/${caseId}/triage`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function listOrgCaseNotes(orgId: string, caseId: string): Promise<NoteOut[]> {
  return apiRequest<NoteOut[]>(`/admin/orgs/${orgId}/cases/${caseId}/notes`);
}

export async function addOrgCaseNote(
  orgId: string,
  caseId: string,
  payload: NoteIn,
): Promise<NoteOut> {
  return apiRequest<NoteOut>(`/admin/orgs/${orgId}/cases/${caseId}/notes`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getOrgCaseThread(orgId: string, caseId: string): Promise<ThreadOut> {
  return apiRequest<ThreadOut>(`/admin/orgs/${orgId}/cases/${caseId}/thread`);
}

export async function postOrgCaseThread(
  orgId: string,
  caseId: string,
  payload: MessageIn,
): Promise<Posted> {
  return apiRequest<Posted>(`/admin/orgs/${orgId}/cases/${caseId}/thread`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------- Referrals
export async function listOrgReferrals(orgId: string): Promise<ReferralServiceOut[]> {
  return apiRequest<ReferralServiceOut[]>(`/admin/orgs/${orgId}/referrals`);
}

export async function referOrgCase(
  orgId: string,
  caseId: string,
  payload: ReferIn,
): Promise<AdminReferralOut> {
  return apiRequest<AdminReferralOut>(`/admin/orgs/${orgId}/cases/${caseId}/refer`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------- AI Panel (gated)
export async function aiTriageCase(
  orgId: string,
  payload: { items: Array<{ category: string; severity: string; reason_codes?: string[]; captured_at?: string }> },
): Promise<TriageOut> {
  return apiRequest<TriageOut>(`/admin/orgs/${orgId}/ai/triage`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function aiSummarizeCase(
  orgId: string,
  payload: { texts: string[]; lang?: string },
): Promise<SummaryOut> {
  return apiRequest<SummaryOut>(`/admin/orgs/${orgId}/ai/summarize`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function aiSuggestActions(
  orgId: string,
  payload: { category: string; severity: string; allow_referral?: boolean; lang?: string },
): Promise<ActionsOut> {
  return apiRequest<ActionsOut>(`/admin/orgs/${orgId}/ai/actions`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function aiDraftReport(
  orgId: string,
  payload: { case_code: string; summary: string; platform?: string; lang?: string },
): Promise<ReportOut> {
  return apiRequest<ReportOut>(`/admin/orgs/${orgId}/ai/draft-report`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function aiTranslateText(
  orgId: string,
  payload: { text: string; target_lang: string },
): Promise<TranslateOut> {
  return apiRequest<TranslateOut>(`/admin/orgs/${orgId}/ai/translate`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------- Verification Queue
export interface VerificationQueueItem {
  id: string;
  user_id: string;
  status: string;
  submitted_at: string;
}

export async function listVerificationQueue(): Promise<VerificationQueueItem[]> {
  return apiRequest<VerificationQueueItem[]>("/admin/verification/queue");
}

export async function decideVerification(
  verificationId: string,
  decision: "approved" | "rejected",
  reason?: string,
): Promise<unknown> {
  return apiRequest(`/admin/verification/${verificationId}/decision`, {
    method: "POST",
    body: JSON.stringify({ decision, reason }),
  });
}

// ---------------------------------------------------------------- Super Admin
export interface SuperOrgRecord {
  id: string;
  name: string;
  status: string;
  plan?: string;
}

export async function listSuperOrgs(): Promise<SuperOrgRecord[]> {
  return apiRequest<SuperOrgRecord[]>("/superadmin/orgs");
}

export async function createSuperOrg(payload: { name: string }): Promise<SuperOrgRecord> {
  return apiRequest<SuperOrgRecord>("/superadmin/orgs", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function setSuperOrgStatus(
  orgId: string,
  status: "active" | "suspended",
): Promise<SuperOrgRecord> {
  return apiRequest<SuperOrgRecord>(`/superadmin/orgs/${orgId}`, {
    method: "PATCH",
    body: JSON.stringify({ status }),
  });
}

export async function activateOrgPlan(
  orgId: string,
  payload: { plan: string; months?: number },
): Promise<SubscriptionOut> {
  return apiRequest<SubscriptionOut>(`/superadmin/orgs/${orgId}/subscription/activate`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function suspendOrgPlan(orgId: string): Promise<SubscriptionOut> {
  return apiRequest<SubscriptionOut>(`/superadmin/orgs/${orgId}/subscription/suspend`, {
    method: "POST",
  });
}

export async function resetUserMfa(userId: string): Promise<void> {
  return apiRequest<void>(`/superadmin/mfa/${userId}`, { method: "DELETE" });
}

export async function revokeUserVerification(userId: string): Promise<void> {
  return apiRequest<void>(`/admin/verification/users/${userId}/revoke`, {
    method: "POST",
  });
}

export async function getOrgInsightsOverview(orgId: string): Promise<Record<string, unknown>> {
  return apiRequest<Record<string, unknown>>(`/insights/orgs/${orgId}/overview`);
}
