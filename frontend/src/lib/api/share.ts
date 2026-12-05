import type {
  DraftOut,
  MessageIn,
  OrgSummary,
  Posted,
  PreviewOut,
  ShareIn,
  ShareOut,
  ThreadOut,
} from "@/types";
import { apiRequest, apiUploadOctet } from "./client";

/** Lists active organisations that can receive shared cases. */
export async function listReceivingOrgs(): Promise<OrgSummary[]> {
  return apiRequest<OrgSummary[]>("/share/orgs");
}

/** Previews exactly what will leave the device and returns recipient public keys. */
export async function previewShare(params: {
  org_id: string;
  mode: "anonymous" | "identified";
  items?: number;
  allow_referral?: boolean;
  lang?: string;
}): Promise<PreviewOut> {
  const q = new URLSearchParams({
    org_id: params.org_id,
    mode: params.mode,
    items: String(params.items ?? 1),
    allow_referral: String(Boolean(params.allow_referral)),
  });
  if (params.lang) q.set("lang", params.lang);
  return apiRequest<PreviewOut>(`/share/preview?${q.toString()}`);
}

/** Creates a share draft with per-recipient wrapped item keys. */
export async function createShareDraft(payload: ShareIn): Promise<DraftOut> {
  return apiRequest<DraftOut>("/share", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Uploads one re-encrypted item ciphertext (application/octet-stream). */
export async function uploadShareItemBlob(
  shareId: string,
  itemId: string,
  ciphertext: Uint8Array,
): Promise<void> {
  await apiUploadOctet(`/share/${shareId}/items/${itemId}`, ciphertext, "PUT");
}

/** Explicitly submits a completed share draft to the organisation's inbox. */
export async function submitShare(shareId: string): Promise<ShareOut> {
  return apiRequest<ShareOut>(`/share/${shareId}/submit`, { method: "POST" });
}

/** Lists the user's shared cases and their current status. */
export async function listShares(): Promise<ShareOut[]> {
  return apiRequest<ShareOut[]>("/share");
}

/** Fetches one shared case with referrals and thread keys. */
export async function getShare(shareId: string): Promise<ShareOut> {
  return apiRequest<ShareOut>(`/share/${shareId}`);
}

/** Withdraws a shared case, deleting all blobs, wrapped keys, messages, and notes. */
export async function withdrawShare(shareId: string): Promise<ShareOut> {
  return apiRequest<ShareOut>(`/share/${shareId}/withdraw`, { method: "POST" });
}

/** Fetches the encrypted thread for a shared case. */
export async function getShareThread(shareId: string): Promise<ThreadOut> {
  return apiRequest<ThreadOut>(`/share/${shareId}/thread`);
}

/** Posts an encrypted message to the organisation on a shared case thread. */
export async function postShareThreadMessage(
  shareId: string,
  payload: MessageIn,
): Promise<Posted> {
  return apiRequest<Posted>(`/share/${shareId}/thread`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
