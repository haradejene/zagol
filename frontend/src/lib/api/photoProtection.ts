import type {
  CodeRedStepsOut,
  GroupBlocklistIn,
  GroupBlocklistOut,
  HashCheckIn,
  HashCheckOut,
  HashOut,
  HashRegisterIn,
  TakedownPackIn,
  TakedownPackOut,
} from "@/types";
import { apiRequest } from "./client";

/** Lists registered perceptual hashes (hashes only, never raw images). */
export async function listPhotoHashes(): Promise<HashOut[]> {
  return apiRequest<HashOut[]>("/photo/hashes");
}

/** Registers a client-computed perceptual hash (dhash 16 hex or pdq 64 hex). */
export async function registerPhotoHash(payload: HashRegisterIn): Promise<HashOut> {
  return apiRequest<HashOut>("/photo/hashes", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Removes a registered perceptual hash. */
export async function deletePhotoHash(hashId: string): Promise<void> {
  return apiRequest<void>(`/photo/hashes/${hashId}`, { method: "DELETE" });
}

/** Checks a client-computed perceptual hash against stored hashes by Hamming distance. */
export async function checkPhotoHash(payload: HashCheckIn): Promise<HashCheckOut> {
  return apiRequest<HashCheckOut>("/photo/check", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Opts a Telegram group in or out of Hash-Shield matching (FR-TG-8). */
export async function setGroupBlocklist(
  payload: GroupBlocklistIn,
): Promise<GroupBlocklistOut> {
  return apiRequest<GroupBlocklistOut>("/photo/group-blocklist", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Fetches localized Code Red emergency steps and honest limits. */
export async function getCodeRedSteps(lang?: string): Promise<CodeRedStepsOut> {
  const query = lang ? `?lang=${encodeURIComponent(lang)}` : "";
  return apiRequest<CodeRedStepsOut>(`/codered/steps${query}`);
}

/** Builds platform-specific takedown packs from templates (never auto-submitted). */
export async function createTakedownPack(
  payload: TakedownPackIn,
): Promise<TakedownPackOut> {
  return apiRequest<TakedownPackOut>("/codered/takedown-pack", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
