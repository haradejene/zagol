import { apiRequest } from "./client";

// Wire shapes follow Backend/app/verification/schemas.py. Every POST that starts or completes a
// verification carries `consent: true` (FR-REG-8): the page sends it only from the button the user
// presses after the consent notice is shown.

interface VerificationRecordSummary {
  id: string;
  route: string;
  status: string;
  decided_at?: string | null;
  created_at: string;
}

interface StatusWire {
  tier: number;
  records: VerificationRecordSummary[];
  pending_vouches_received?: number | null;
  pending_vouches_required?: number | null;
}

export interface VerificationStatusOut {
  tier: number;
  /** Status of the most recent attempt, or "none". */
  status: string;
  verified_at?: string | null;
  pending_vouches_received?: number | null;
  pending_vouches_required?: number | null;
}

interface ConsentWire {
  what_collected: string;
  why: string;
  retention: string;
}

export interface VerificationConsentOut {
  text: string;
}

export async function getVerificationConsentInfo(): Promise<VerificationConsentOut> {
  const info = await apiRequest<ConsentWire>("/verification/consent-info");
  return { text: [info.what_collected, info.why, info.retention].filter(Boolean).join(" ") };
}

export async function getVerificationStatus(): Promise<VerificationStatusOut> {
  const st = await apiRequest<StatusWire>("/verification/status");
  const latest = st.records[0];
  const approved = st.records.find((r) => r.status === "approved");
  return {
    tier: st.tier,
    status: latest?.status ?? "none",
    verified_at: approved?.decided_at ?? null,
    pending_vouches_received: st.pending_vouches_received,
    pending_vouches_required: st.pending_vouches_required,
  };
}

export async function redeemVerificationQr(token: string): Promise<unknown> {
  return apiRequest("/verification/qr/redeem", {
    method: "POST",
    body: JSON.stringify({ token, consent: true }),
  });
}

export async function requestVouch(): Promise<{ code: string; expires_at?: string }> {
  const res = await apiRequest<{ vouch_code: string; expires_at: string }>(
    "/verification/vouch/request",
    { method: "POST", body: JSON.stringify({ consent: true }) },
  );
  return { code: res.vouch_code, expires_at: res.expires_at };
}

export async function submitVouch(code: string): Promise<unknown> {
  return apiRequest("/verification/vouch", {
    method: "POST",
    body: JSON.stringify({ vouch_code: code }),
  });
}

export interface IdChallenge {
  challenge_id: string;
  prompt: string;
  liveness_action: string;
}

export async function startIdChallenge(): Promise<IdChallenge> {
  const res = await apiRequest<{ verification_id: string; instructions: string; liveness_action: string }>(
    "/verification/id/challenge",
    { method: "POST", body: JSON.stringify({ consent: true }) },
  );
  return {
    challenge_id: res.verification_id,
    prompt: res.instructions,
    liveness_action: res.liveness_action,
  };
}

export async function submitIdVerification(formData: FormData): Promise<unknown> {
  return apiRequest("/verification/id/submit", {
    method: "POST",
    body: formData,
  });
}
