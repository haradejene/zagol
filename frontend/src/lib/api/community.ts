import type {
  CommunityAccess,
  CommunityMemberAction,
  CommunityMessage,
  CommunityRoomId,
} from "@/types";
import { apiRequest } from "./client";

export async function getCommunityAccess(): Promise<CommunityAccess> {
  return apiRequest<CommunityAccess>("/community/access");
}

export async function joinCommunity(
  rulesVersion: string,
): Promise<{ joined: boolean }> {
  return apiRequest<{ joined: boolean }>("/community/join", {
    method: "POST",
    body: JSON.stringify({ rules_version: rulesVersion, accepted: true }),
  });
}

export async function listCommunityMessages(
  roomId: CommunityRoomId,
): Promise<CommunityMessage[]> {
  return apiRequest<CommunityMessage[]>(
    `/community/rooms/${roomId}/messages?limit=50`,
  );
}

export async function sendCommunityMessage(
  roomId: CommunityRoomId,
  body: string,
): Promise<CommunityMessage> {
  return apiRequest<CommunityMessage>(`/community/rooms/${roomId}/messages`, {
    method: "POST",
    body: JSON.stringify({ body }),
  });
}

export async function deleteCommunityMessage(messageId: string): Promise<void> {
  await apiRequest<{ deleted: boolean }>(`/community/messages/${messageId}`, {
    method: "DELETE",
  });
}

export async function reportCommunityMessage(
  messageId: string,
  reason: "harassment" | "privacy" | "unsafe_advice" | "other",
): Promise<void> {
  await apiRequest<{ reported: boolean }>(
    `/community/messages/${messageId}/reports`,
    { method: "POST", body: JSON.stringify({ reason }) },
  );
}

export async function setCommunityMemberAction(
  messageId: string,
  action: "mute" | "block",
  enabled: boolean,
): Promise<void> {
  await apiRequest<{ enabled: boolean }>(
    `/community/messages/${messageId}/actions/${action}`,
    { method: "POST", body: JSON.stringify({ enabled }) },
  );
}

export async function listCommunityMemberActions(
  roomId: CommunityRoomId,
): Promise<CommunityMemberAction[]> {
  return apiRequest<CommunityMemberAction[]>(
    `/community/rooms/${roomId}/actions`,
  );
}

export async function deleteCommunityMemberAction(
  actionId: string,
): Promise<void> {
  await apiRequest<{ deleted: boolean }>(`/community/actions/${actionId}`, {
    method: "DELETE",
  });
}
