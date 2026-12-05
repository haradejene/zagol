import type {
  AcceptIn,
  AcceptOut,
  AlertIn,
  AlertOut,
  ContactOut,
  DangerProtocolIn,
  DangerProtocolOut,
  GrantIn,
  InviteIn,
  InviteOut,
  PublicKeyIn,
  RevokeIn,
  TakeoverItemOut,
  TakeoverOut,
} from "@/types";
import { apiBlob, apiRequest } from "./client";

/** Lists the user's trusted contacts (max 5). */
export async function listCircleContacts(): Promise<ContactOut[]> {
  return apiRequest<ContactOut[]>("/circle/contacts");
}

/** Creates a one-time invitation for a trusted contact (never messages them first). */
export async function inviteCircleContact(payload: InviteIn): Promise<InviteOut> {
  return apiRequest<InviteOut>("/circle/contacts", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Revokes a trusted contact and all their take-over grants immediately. */
export async function revokeCircleContact(contactId: string): Promise<void> {
  return apiRequest<void>(`/circle/contacts/${contactId}`, { method: "DELETE" });
}

/** Accepts a phone-link invitation by token (optionally registering an X25519 public key). */
export async function acceptCircleInvitation(payload: AcceptIn): Promise<AcceptOut> {
  return apiRequest<AcceptOut>("/circle/invitations/accept", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Registers the signed-in contact's X25519 public key for a circle membership. */
export async function putMembershipPublicKey(
  contactId: string,
  payload: PublicKeyIn,
): Promise<void> {
  return apiRequest<void>(`/circle/memberships/${contactId}/public-key`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

/** Sends a neutral "I need help" alert to accepted contacts (location opt-in only). */
export async function sendCircleAlert(payload: AlertIn): Promise<AlertOut> {
  return apiRequest<AlertOut>("/circle/alert", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Sends a silent duress alert (FR-CIR-4). */
export async function sendDuressAlert(payload: AlertIn): Promise<AlertOut> {
  return apiRequest<AlertOut>("/circle/duress", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Runs Danger Protocol assessment and returns emergency contacts + optional alert. */
export async function runDangerProtocol(
  payload: DangerProtocolIn,
): Promise<DangerProtocolOut> {
  return apiRequest<DangerProtocolOut>("/circle/danger-protocol", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Grants a trusted contact read access to selected items (re-wrapped client-side). */
export async function grantTakeover(payload: GrantIn): Promise<TakeoverOut> {
  return apiRequest<TakeoverOut>("/circle/takeover/grant", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Revokes take-over access for some or all items immediately. */
export async function revokeTakeover(payload: RevokeIn): Promise<TakeoverOut> {
  return apiRequest<TakeoverOut>("/circle/takeover/revoke", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Lists items granted to the signed-in contact by an owner. */
export async function listTakeoverItems(ownerId: string): Promise<TakeoverItemOut[]> {
  return apiRequest<TakeoverItemOut[]>(`/circle/takeover/${ownerId}/items`);
}

/** Downloads ciphertext for one granted take-over item. */
export async function downloadTakeoverBlob(
  ownerId: string,
  itemId: string,
): Promise<Uint8Array> {
  return apiBlob(`/circle/takeover/${ownerId}/items/${itemId}/blob`);
}
