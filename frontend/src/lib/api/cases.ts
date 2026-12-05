import type {
  CaseCategory,
  CaseChainOut,
  CaseOut,
  EvidenceSource,
  ItemCreateOut,
  ItemOut,
  Severity,
} from "@/types";
import type { SealedItemPackage } from "@/lib/crypto";
import { apiBlob, apiRequest } from "./client";

export async function listCases(limit = 50): Promise<CaseOut[]> {
  return apiRequest<CaseOut[]>(`/cases?limit=${limit}`);
}

export async function getCase(caseId: string): Promise<CaseOut> {
  return apiRequest<CaseOut>(`/cases/${caseId}`);
}

export async function createCase(payload: {
  title_ct: string;
  insight_opt_in?: boolean;
}): Promise<CaseOut> {
  return apiRequest<CaseOut>("/cases", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function patchCase(
  caseId: string,
  payload: {
    title_ct?: string;
    status?: "open" | "archived";
    insight_opt_in?: boolean;
  },
): Promise<CaseOut> {
  return apiRequest<CaseOut>(`/cases/${caseId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export interface CaseNotesOut {
  notes_ct: string | null;
  updated_at: string | null;
}

/** Her encrypted case notes (FR-EVD-9). Ciphertext only; kept apart from items and the chain. */
export async function getCaseNotes(caseId: string): Promise<CaseNotesOut> {
  return apiRequest<CaseNotesOut>(`/cases/${caseId}/notes`);
}

export async function putCaseNotes(caseId: string, notesCt: string | null): Promise<CaseNotesOut> {
  return apiRequest<CaseNotesOut>(`/cases/${caseId}/notes`, {
    method: "PUT",
    body: JSON.stringify({ notes_ct: notesCt }),
  });
}

export async function deleteCase(caseId: string): Promise<void> {
  return apiRequest<void>(`/cases/${caseId}`, { method: "DELETE" });
}

export async function uploadEncryptedItem(
  caseId: string,
  sealed: SealedItemPackage,
): Promise<ItemCreateOut> {
  const form = new FormData();
  form.append("file", sealed.ciphertextBlob, "ciphertext.bin");
  form.append("metadata", JSON.stringify(sealed.metadata));
  return apiRequest<ItemCreateOut>(`/cases/${caseId}/items`, {
    method: "POST",
    body: form,
  });
}

export async function listCaseItems(
  caseId: string,
  filters?: {
    severity?: Severity;
    category?: CaseCategory;
    source?: EvidenceSource;
    since?: string;
    until?: string;
    sender_tag?: string;
    limit?: number;
  },
): Promise<ItemOut[]> {
  const params = new URLSearchParams();
  if (filters) {
    for (const [key, val] of Object.entries(filters)) {
      if (val !== undefined && val !== "") {
        params.set(key, String(val));
      }
    }
  }
  const qs = params.toString();
  return apiRequest<ItemOut[]>(`/cases/${caseId}/items${qs ? `?${qs}` : ""}`);
}

export async function getCaseChain(caseId: string): Promise<CaseChainOut> {
  return apiRequest<CaseChainOut>(`/cases/${caseId}/chain`);
}

export async function downloadItemBlob(itemId: string): Promise<Uint8Array> {
  return apiBlob(`/items/${itemId}/blob`);
}

export async function deleteItem(itemId: string): Promise<void> {
  return apiRequest<void>(`/items/${itemId}`, { method: "DELETE" });
}
