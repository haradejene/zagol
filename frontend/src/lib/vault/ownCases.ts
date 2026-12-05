/**
 * The vault the open PIN unlocked (FR-SAF-4). The server returns every case of the account; a case
 * whose title the open key cannot decrypt belongs to the other key slot (real vault vs decoy) and is
 * dropped, never shown as "locked". Under the duress PIN nothing hints that another vault exists.
 */

import { listCases } from "@/lib/api";
import { decryptCaseTitle, type UnlockedVaultKeys } from "@/lib/crypto";
import type { CaseOut } from "@/types";

export interface OwnCase {
  raw: CaseOut;
  title: string;
}

type Decrypt = (titleCt: string, keys: UnlockedVaultKeys) => Promise<string>;

/** Pure filter, separated from the API call for tests. */
export async function filterOwnCases(
  rows: CaseOut[],
  keys: UnlockedVaultKeys,
  decrypt: Decrypt = decryptCaseTitle,
): Promise<OwnCase[]> {
  const own: OwnCase[] = [];
  for (const raw of rows) {
    try {
      own.push({ raw, title: await decrypt(raw.title_ct, keys) });
    } catch {
      // Other key slot: not part of this vault.
    }
  }
  return own;
}

export async function listOwnCases(keys: UnlockedVaultKeys): Promise<OwnCase[]> {
  return filterOwnCases(await listCases(100), keys);
}
