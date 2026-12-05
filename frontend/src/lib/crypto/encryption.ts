/**
 * Zero-knowledge libsodium cryptography (Backend/docs/CRYPTO_CONTRACT.md & app/vault/).
 *
 * Uses libsodium-wrappers-sumo:
 * - Unpadded base64url encoding on the wire
 * - Argon2id + SecretBox two-slot key bag (primary + alternate decoy/filler)
 * - X25519 SealedBox item-key wrapping
 * - XChaCha20-Poly1305 AEAD bound to (item_id, case_id, user_id)
 * - Salted SHA-256 canonical item hashes & Ed25519 receipt verification
 */

import type {
  CaseCategory,
  CaseChainOut,
  EvidenceSource,
  KdfParams,
  KeyBagIn,
  KeyBagOut,
  KeySlot,
  Severity,
} from "@/types";

type SodiumInstance = typeof import("libsodium-wrappers-sumo");

let sodiumPromise: Promise<SodiumInstance> | null = null;

export async function getSodium(): Promise<SodiumInstance> {
  if (!sodiumPromise) {
    sodiumPromise = (async () => {
      const mod = await import("libsodium-wrappers-sumo");
      const sodium =
        (mod as unknown as { default?: SodiumInstance }).default ?? mod;
      await sodium.ready;
      return sodium;
    })();
  }
  return sodiumPromise;
}

// ------------------------------------------------------------------ Encodings & UUID helpers

export async function toB64u(bytes: Uint8Array): Promise<string> {
  const s = await getSodium();
  return s.to_base64(bytes, s.base64_variants.URLSAFE_NO_PADDING);
}

export async function fromB64u(encoded: string): Promise<Uint8Array> {
  const s = await getSodium();
  return s.from_base64(encoded, s.base64_variants.URLSAFE_NO_PADDING);
}

export function concatBytes(...parts: Uint8Array[]): Uint8Array {
  const total = parts.reduce((acc, p) => acc + p.byteLength, 0);
  const out = new Uint8Array(total);
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += part.byteLength;
  }
  return out;
}

export function uuidToBytes16(id: string): Uint8Array {
  const hex = id.replace(/-/g, "").toLowerCase();
  if (!/^[0-9a-f]{32}$/.test(hex)) {
    throw new Error(`Invalid UUID: ${id}`);
  }
  const out = new Uint8Array(16);
  for (let i = 0; i < 16; i += 1) {
    out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

export function generateUuidV4(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  throw new Error("Secure UUID generator unavailable");
}

export function formatUtcMs(dateOrIso: Date | string): string {
  const d = typeof dateOrIso === "string" ? new Date(dateOrIso) : dateOrIso;
  if (Number.isNaN(d.getTime())) {
    throw new Error("Invalid timestamp");
  }
  return d.toISOString();
}

// ------------------------------------------------------------------ Code-only Auth & Key Bag

export interface UnlockedVaultKeys {
  userId: string;
  slot: "primary" | "alternate";
  publicKey: Uint8Array;
  privateKey: Uint8Array;
  senderHmacKey: Uint8Array;
}

// Held strictly in RAM during an active unlocked session; wiped on Quick Exit / Panic / Logout /
// auto-lock. Listeners (the PIN lock gate) hear every change; they never receive key material.
let unlockedKeysInMemory: UnlockedVaultKeys | null = null;
const vaultKeyListeners = new Set<() => void>();

function notifyVaultKeyListeners(): void {
  for (const listener of vaultKeyListeners) listener();
}

/** Subscribe to lock/unlock changes. Returns the unsubscribe function. */
export function subscribeVaultKeys(listener: () => void): () => void {
  vaultKeyListeners.add(listener);
  return () => {
    vaultKeyListeners.delete(listener);
  };
}

export function setUnlockedVaultKeys(keys: UnlockedVaultKeys): void {
  if (unlockedKeysInMemory && unlockedKeysInMemory !== keys) {
    unlockedKeysInMemory.privateKey.fill(0);
    unlockedKeysInMemory.senderHmacKey.fill(0);
  }
  unlockedKeysInMemory = keys;
  notifyVaultKeyListeners();
}

export function getUnlockedVaultKeys(userId?: string): UnlockedVaultKeys | null {
  if (!unlockedKeysInMemory) return null;
  if (userId && unlockedKeysInMemory.userId !== userId) return null;
  return unlockedKeysInMemory;
}

export function clearUnlockedVaultKeys(): void {
  if (unlockedKeysInMemory) {
    unlockedKeysInMemory.privateKey.fill(0);
    unlockedKeysInMemory.senderHmacKey.fill(0);
    unlockedKeysInMemory = null;
    notifyVaultKeyListeners();
  }
}

export async function deriveCodeSecret(
  phrase: string,
  accountCode?: string,
): Promise<string> {
  const s = await getSodium();
  const encoder = new TextEncoder();
  const saltInput = accountCode
    ? concatBytes(encoder.encode("zagol-code-v1"), encoder.encode(accountCode))
    : encoder.encode("zagol-code-v1-registration");
  const salt = s.crypto_generichash(16, saltInput, null);
  const secretBytes = s.crypto_pwhash(
    32,
    phrase,
    salt,
    s.crypto_pwhash_OPSLIMIT_INTERACTIVE,
    s.crypto_pwhash_MEMLIMIT_INTERACTIVE,
    s.crypto_pwhash_ALG_ARGON2ID13,
  );
  return s.to_base64(secretBytes, s.base64_variants.URLSAFE_NO_PADDING);
}

async function wrapKeySlot(
  publicKey: Uint8Array,
  privateKey: Uint8Array,
  secretInput: string | Uint8Array,
): Promise<KeySlot> {
  const s = await getSodium();
  const salt = s.randombytes_buf(16);
  const opslimit = s.crypto_pwhash_OPSLIMIT_INTERACTIVE;
  const memlimit = s.crypto_pwhash_MEMLIMIT_INTERACTIVE;
  const kek = s.crypto_pwhash(
    32,
    secretInput,
    salt,
    opslimit,
    memlimit,
    s.crypto_pwhash_ALG_ARGON2ID13,
  );
  const nonce = s.randombytes_buf(24);
  const cipher = s.crypto_secretbox_easy(privateKey, nonce, kek);
  const wrapped = concatBytes(nonce, cipher);
  kek.fill(0);

  const kdf_params: KdfParams = {
    alg: "argon2id13",
    opslimit,
    memlimit,
    salt: s.to_base64(salt, s.base64_variants.URLSAFE_NO_PADDING),
  };
  return {
    public_key: s.to_base64(publicKey, s.base64_variants.URLSAFE_NO_PADDING),
    wrapped_private_key: s.to_base64(wrapped, s.base64_variants.URLSAFE_NO_PADDING),
    kdf_params,
  };
}

async function tryUnwrapSlot(
  slot: KeySlot,
  pin: string,
): Promise<{ publicKey: Uint8Array; privateKey: Uint8Array } | null> {
  const s = await getSodium();
  const salt = s.from_base64(
    slot.kdf_params.salt,
    s.base64_variants.URLSAFE_NO_PADDING,
  );
  const wrapped = s.from_base64(
    slot.wrapped_private_key,
    s.base64_variants.URLSAFE_NO_PADDING,
  );
  if (wrapped.byteLength < 25) return null;
  const nonce = wrapped.slice(0, 24);
  const cipher = wrapped.slice(24);
  const kek = s.crypto_pwhash(
    32,
    pin,
    salt,
    slot.kdf_params.opslimit,
    slot.kdf_params.memlimit,
    s.crypto_pwhash_ALG_ARGON2ID13,
  );
  try {
    const privateKey = s.crypto_secretbox_open_easy(cipher, nonce, kek);
    const publicKey = s.from_base64(
      slot.public_key,
      s.base64_variants.URLSAFE_NO_PADDING,
    );
    return { publicKey, privateKey };
  } catch {
    return null;
  } finally {
    kek.fill(0);
  }
}

export async function createKeyBagPayload(options: {
  userId: string;
  pin: string;
  duressPin?: string;
  expectedVersion?: number;
}): Promise<{ payload: KeyBagIn; unlocked: UnlockedVaultKeys }> {
  const s = await getSodium();
  const primaryKp = s.crypto_box_keypair();
  const altKp = s.crypto_box_keypair();
  const primarySlot = await wrapKeySlot(
    primaryKp.publicKey,
    primaryKp.privateKey,
    options.pin,
  );
  const altSecret = options.duressPin ?? s.randombytes_buf(32);
  const alternateSlot = await wrapKeySlot(
    altKp.publicKey,
    altKp.privateKey,
    altSecret,
  );
  altKp.privateKey.fill(0);

  const senderHmacKey = s.crypto_generichash(
    32,
    concatBytes(new TextEncoder().encode("zagol-sender-tag-v1:"), primaryKp.privateKey),
    null,
  );

  return {
    payload: {
      primary: primarySlot,
      alternate: alternateSlot,
      expected_version: options.expectedVersion ?? 0,
    },
    unlocked: {
      userId: options.userId,
      slot: "primary",
      publicKey: primaryKp.publicKey,
      privateKey: primaryKp.privateKey,
      senderHmacKey,
    },
  };
}

export async function unlockKeyBag(
  userId: string,
  bag: KeyBagOut,
  pin: string,
): Promise<UnlockedVaultKeys> {
  const s = await getSodium();
  const primary = await tryUnwrapSlot(bag.primary, pin);
  if (primary) {
    const senderHmacKey = s.crypto_generichash(
      32,
      concatBytes(new TextEncoder().encode("zagol-sender-tag-v1:"), primary.privateKey),
      null,
    );
    return { userId, slot: "primary", ...primary, senderHmacKey };
  }
  const alternate = await tryUnwrapSlot(bag.alternate, pin);
  if (alternate) {
    const senderHmacKey = s.crypto_generichash(
      32,
      concatBytes(new TextEncoder().encode("zagol-sender-tag-v1:"), alternate.privateKey),
      null,
    );
    return { userId, slot: "alternate", ...alternate, senderHmacKey };
  }
  throw new Error("Incorrect vault PIN");
}

function keyBagBody(bag: KeyBagOut, primary: KeySlot, alternate: KeySlot): KeyBagIn {
  const strip = (slot: KeySlot): KeySlot => ({
    public_key: slot.public_key,
    wrapped_private_key: slot.wrapped_private_key,
    kdf_params: slot.kdf_params,
  });
  return {
    primary: strip(primary),
    alternate: strip(alternate),
    recovery_wrapped_private_key: bag.recovery_wrapped_private_key ?? undefined,
    expected_version: bag.version,
  };
}

/**
 * Change the PIN of the slot that is open now (FR-SAF-3). Opened with the duress PIN, this re-wraps
 * the decoy slot, so a PIN change forced in the decoy vault can never touch the real vault.
 */
export async function rewrapOpenSlot(
  bag: KeyBagOut,
  keys: UnlockedVaultKeys,
  newPin: string,
): Promise<KeyBagIn> {
  const rewrapped = await wrapKeySlot(keys.publicKey, keys.privateKey, newPin);
  return keys.slot === "primary"
    ? keyBagBody(bag, rewrapped, bag.alternate)
    : keyBagBody(bag, bag.primary, rewrapped);
}

/**
 * Set (or remove, with no PIN) the duress PIN: a fresh decoy keypair in the alternate slot, or
 * filler wrapped with a discarded random key (CRYPTO_CONTRACT section 3). Only valid from the
 * primary slot; the old decoy vault's cases become unreadable.
 */
export async function replaceAlternateSlot(
  bag: KeyBagOut,
  duressPin?: string,
): Promise<KeyBagIn> {
  const s = await getSodium();
  const kp = s.crypto_box_keypair();
  const secret = duressPin ?? s.randombytes_buf(32);
  const alternate = await wrapKeySlot(kp.publicKey, kp.privateKey, secret);
  kp.privateKey.fill(0);
  if (secret instanceof Uint8Array) secret.fill(0);
  return keyBagBody(bag, bag.primary, alternate);
}

// ------------------------------------------------------------------ Case Titles & Vault Items

export async function encryptCaseTitle(
  title: string,
  keys: UnlockedVaultKeys,
): Promise<string> {
  const s = await getSodium();
  const itemKey = s.randombytes_buf(32);
  const wrapped = s.crypto_box_seal(itemKey, keys.publicKey);
  const nonce = s.randombytes_buf(24);
  const aad = concatBytes(
    uuidToBytes16(keys.userId),
    new TextEncoder().encode("case-title"),
  );
  const cipher = s.crypto_aead_xchacha20poly1305_ietf_encrypt(
    new TextEncoder().encode(title),
    aad,
    null,
    nonce,
    itemKey,
  );
  itemKey.fill(0);
  const lenPrefix = new Uint8Array([
    (wrapped.byteLength >> 8) & 0xff,
    wrapped.byteLength & 0xff,
  ]);
  return s.to_base64(
    concatBytes(lenPrefix, wrapped, nonce, cipher),
    s.base64_variants.URLSAFE_NO_PADDING,
  );
}

export async function decryptCaseTitle(
  titleCtB64u: string,
  keys: UnlockedVaultKeys,
): Promise<string> {
  const s = await getSodium();
  const raw = s.from_base64(titleCtB64u, s.base64_variants.URLSAFE_NO_PADDING);
  if (raw.byteLength < 3) throw new Error("Malformed encrypted case title");
  const wlen = (raw[0] << 8) | raw[1];
  const wrapped = raw.slice(2, 2 + wlen);
  const blob = raw.slice(2 + wlen);
  const nonce = blob.slice(0, 24);
  const cipher = blob.slice(24);
  const itemKey = s.crypto_box_seal_open(wrapped, keys.publicKey, keys.privateKey);
  try {
    const aad = concatBytes(
      uuidToBytes16(keys.userId),
      new TextEncoder().encode("case-title"),
    );
    const plain = s.crypto_aead_xchacha20poly1305_ietf_decrypt(
      null,
      cipher,
      aad,
      nonce,
      itemKey,
    );
    return new TextDecoder().decode(plain);
  } finally {
    itemKey.fill(0);
  }
}

/**
 * Her private case notes (FR-EVD-9): same sealed-field format as the title, with the AAD bound to
 * the case (`uuid16(user) || "case-notes" || uuid16(case)`), so notes cannot be moved between
 * cases or swapped with a title. Matches `VaultClient.encrypt_title(context=b"case-notes" + id)`.
 */
function notesAad(keys: UnlockedVaultKeys, caseId: string): Uint8Array {
  return concatBytes(
    uuidToBytes16(keys.userId),
    new TextEncoder().encode("case-notes"),
    uuidToBytes16(caseId),
  );
}

export async function encryptCaseNotes(
  notes: string,
  caseId: string,
  keys: UnlockedVaultKeys,
): Promise<string> {
  const s = await getSodium();
  const itemKey = s.randombytes_buf(32);
  try {
    const wrapped = s.crypto_box_seal(itemKey, keys.publicKey);
    const nonce = s.randombytes_buf(24);
    const cipher = s.crypto_aead_xchacha20poly1305_ietf_encrypt(
      new TextEncoder().encode(notes),
      notesAad(keys, caseId),
      null,
      nonce,
      itemKey,
    );
    const lenPrefix = new Uint8Array([(wrapped.byteLength >> 8) & 0xff, wrapped.byteLength & 0xff]);
    return s.to_base64(concatBytes(lenPrefix, wrapped, nonce, cipher), s.base64_variants.URLSAFE_NO_PADDING);
  } finally {
    itemKey.fill(0);
  }
}

export async function decryptCaseNotes(
  notesCtB64u: string,
  caseId: string,
  keys: UnlockedVaultKeys,
): Promise<string> {
  const s = await getSodium();
  const raw = s.from_base64(notesCtB64u, s.base64_variants.URLSAFE_NO_PADDING);
  if (raw.byteLength < 3) throw new Error("Malformed encrypted notes");
  const wlen = (raw[0] << 8) | raw[1];
  const wrapped = raw.slice(2, 2 + wlen);
  const blob = raw.slice(2 + wlen);
  const itemKey = s.crypto_box_seal_open(wrapped, keys.publicKey, keys.privateKey);
  try {
    const plain = s.crypto_aead_xchacha20poly1305_ietf_decrypt(
      null,
      blob.slice(24),
      notesAad(keys, caseId),
      blob.slice(0, 24),
      itemKey,
    );
    return new TextDecoder().decode(plain);
  } finally {
    itemKey.fill(0);
  }
}

/**
 * Canonical AAD matching `Backend/app/vault/crypto.py:build_item_aad`:
 * `b"zagol-item-aad-v1:" || uuid16(item_id) || uuid16(case_id) || uuid16(user_id)`.
 */
export function buildItemAad(
  itemId: string,
  caseId: string,
  userId: string,
): Uint8Array {
  return concatBytes(
    new TextEncoder().encode("zagol-item-aad-v1:"),
    uuidToBytes16(itemId),
    uuidToBytes16(caseId),
    uuidToBytes16(userId),
  );
}

export interface SealedItemPackage {
  ciphertextBlob: Blob;
  metadata: {
    item_id: string;
    source: EvidenceSource;
    wrapped_item_key: string;
    sender_ct: string | null;
    sender_tag: string | null;
    captured_at: string;
    category: CaseCategory;
    severity: Severity;
    reason_codes: string[];
    item_hash: string;
    mime: string;
    expected_seq?: number;
  };
}

/** Sender search tag: the same keyed HMAC sealVaultItem stores, so the server matches it blind. */
export async function senderTagFor(sender: string, keys: UnlockedVaultKeys): Promise<string> {
  const s = await getSodium();
  const tag = s.crypto_auth_hmacsha256(new TextEncoder().encode(sender), keys.senderHmacKey);
  return s.to_base64(tag, s.base64_variants.URLSAFE_NO_PADDING);
}

export async function sealVaultItem(options: {
  caseId: string;
  keys: UnlockedVaultKeys;
  content: Uint8Array | string;
  capturedAt?: Date | string;
  mime?: string;
  sender?: string | null;
  category?: CaseCategory;
  severity?: Severity;
  reasonCodes?: string[];
  source?: EvidenceSource;
  expectedSeq?: number;
  itemId?: string;
}): Promise<SealedItemPackage> {
  const s = await getSodium();
  const encoder = new TextEncoder();
  const itemId = options.itemId ?? generateUuidV4();
  const mime = options.mime ?? "text/plain";
  const capturedAtIso = formatUtcMs(options.capturedAt ?? new Date());
  const contentBytes =
    typeof options.content === "string"
      ? encoder.encode(options.content)
      : options.content;

  // Key-sorted JSON matching canonical_envelope_bytes in Backend/tests/helpers/vault_client.py
  const envelopeObj = {
    captured_at: capturedAtIso,
    content_b64: s.to_base64(contentBytes, s.base64_variants.URLSAFE_NO_PADDING),
    mime,
    sender: options.sender ?? null,
    v: 1,
  };
  const envelopeBytes = encoder.encode(JSON.stringify(envelopeObj));

  const salt = s.randombytes_buf(16);
  const saltedPayload = concatBytes(salt, envelopeBytes);
  const itemHash = s.to_hex(s.crypto_hash_sha256(saltedPayload));

  const itemKey = s.randombytes_buf(32);
  const aad = buildItemAad(itemId, options.caseId, options.keys.userId);
  const nonce = s.randombytes_buf(24);
  const cipher = s.crypto_aead_xchacha20poly1305_ietf_encrypt(
    saltedPayload,
    aad,
    null,
    nonce,
    itemKey,
  );
  const blobBytes = concatBytes(nonce, cipher);
  const wrappedItemKey = s.crypto_box_seal(itemKey, options.keys.publicKey);

  let senderCt: string | null = null;
  let senderTag: string | null = null;
  if (options.sender && options.sender.trim()) {
    const senderNonce = s.randombytes_buf(24);
    const senderAad = concatBytes(aad, encoder.encode(":sender"));
    const senderEncrypted = s.crypto_aead_xchacha20poly1305_ietf_encrypt(
      encoder.encode(options.sender),
      senderAad,
      null,
      senderNonce,
      itemKey,
    );
    senderCt = s.to_base64(
      concatBytes(senderNonce, senderEncrypted),
      s.base64_variants.URLSAFE_NO_PADDING,
    );
    const tagBytes = s.crypto_auth_hmacsha256(
      encoder.encode(options.sender),
      options.keys.senderHmacKey,
    );
    senderTag = s.to_base64(tagBytes, s.base64_variants.URLSAFE_NO_PADDING);
  }

  itemKey.fill(0);

  return {
    ciphertextBlob: new Blob([blobBytes.buffer as ArrayBuffer], {
      type: "application/octet-stream",
    }),
    metadata: {
      item_id: itemId,
      source: options.source ?? "app",
      wrapped_item_key: s.to_base64(
        wrappedItemKey,
        s.base64_variants.URLSAFE_NO_PADDING,
      ),
      sender_ct: senderCt,
      sender_tag: senderTag,
      captured_at: capturedAtIso,
      category: options.category ?? "other",
      severity: options.severity ?? "medium",
      reason_codes: options.reasonCodes ?? [],
      item_hash: itemHash,
      mime,
      ...(options.expectedSeq !== undefined
        ? { expected_seq: options.expectedSeq }
        : {}),
    },
  };
}

export async function unsealVaultItem(options: {
  caseId: string;
  itemId: string;
  keys: UnlockedVaultKeys;
  wrappedItemKeyB64u: string;
  ciphertext: Uint8Array;
  expectedItemHash?: string;
  senderCtB64u?: string | null;
}): Promise<{
  contentBytes: Uint8Array;
  contentText: string;
  sender: string | null;
  mime: string;
  capturedAt: string;
}> {
  const s = await getSodium();
  const encoder = new TextEncoder();
  const wrapped = s.from_base64(
    options.wrappedItemKeyB64u,
    s.base64_variants.URLSAFE_NO_PADDING,
  );
  const itemKey = s.crypto_box_seal_open(
    wrapped,
    options.keys.publicKey,
    options.keys.privateKey,
  );
  try {
    if (options.ciphertext.byteLength < 40) {
      throw new Error("Ciphertext blob too short");
    }
    const nonce = options.ciphertext.slice(0, 24);
    const cipher = options.ciphertext.slice(24);
    const aad = buildItemAad(options.itemId, options.caseId, options.keys.userId);
    const saltedPayload = s.crypto_aead_xchacha20poly1305_ietf_decrypt(
      null,
      cipher,
      aad,
      nonce,
      itemKey,
    );
    if (saltedPayload.byteLength < 17) {
      throw new Error("Decrypted payload too short");
    }
    const computedHash = s.to_hex(s.crypto_hash_sha256(saltedPayload));
    if (
      options.expectedItemHash &&
      computedHash !== options.expectedItemHash.toLowerCase()
    ) {
      throw new Error("Item hash verification failed after decryption");
    }
    const envelopeJson = new TextDecoder().decode(saltedPayload.slice(16));
    const envelope = JSON.parse(envelopeJson) as {
      content_b64: string;
      mime: string;
      captured_at: string;
      sender?: string | null;
    };
    const contentBytes = s.from_base64(
      envelope.content_b64,
      s.base64_variants.URLSAFE_NO_PADDING,
    );
    let sender: string | null = envelope.sender ?? null;
    if (options.senderCtB64u) {
      const sRaw = s.from_base64(
        options.senderCtB64u,
        s.base64_variants.URLSAFE_NO_PADDING,
      );
      const sPlain = s.crypto_aead_xchacha20poly1305_ietf_decrypt(
        null,
        sRaw.slice(24),
        concatBytes(aad, encoder.encode(":sender")),
        sRaw.slice(0, 24),
        itemKey,
      );
      sender = new TextDecoder().decode(sPlain);
    }
    return {
      contentBytes,
      contentText: new TextDecoder().decode(contentBytes),
      sender,
      mime: envelope.mime,
      capturedAt: envelope.captured_at,
    };
  } finally {
    itemKey.fill(0);
  }
}

export async function verifyCaseChainAndReceipts(
  chain: CaseChainOut,
): Promise<{ chainValid: boolean; receiptsValid: boolean; brokenSeq: number | null }> {
  const s = await getSodium();
  const encoder = new TextEncoder();
  const vk = s.from_base64(
    chain.server_verify_key,
    s.base64_variants.URLSAFE_NO_PADDING,
  );

  let expectedPrev = chain.genesis_hash;
  let chainValid = true;
  let brokenSeq: number | null = null;

  for (let i = 0; i < chain.items.length; i += 1) {
    const it = chain.items[i];
    const expectedSeq = i + 1;
    if (it.seq !== expectedSeq || it.prev_chain_hash !== expectedPrev) {
      chainValid = false;
      brokenSeq = expectedSeq;
      break;
    }
    const linkBytes = encoder.encode(
      `${expectedPrev}|${it.item_hash}|${formatUtcMs(it.captured_at)}`,
    );
    const recomputed = s.to_hex(s.crypto_hash_sha256(linkBytes));
    if (recomputed !== it.chain_hash) {
      chainValid = false;
      brokenSeq = it.seq;
      break;
    }
    expectedPrev = it.chain_hash;
  }

  let receiptsValid = true;
  for (const r of chain.receipts) {
    const seqBuf = new Uint8Array(8);
    new DataView(seqBuf.buffer).setBigUint64(0, BigInt(r.seq), false);
    const payload = concatBytes(
      encoder.encode("zagol-receipt-v1:"),
      uuidToBytes16(r.case_id),
      seqBuf,
      s.from_hex(r.chain_hash),
      encoder.encode(formatUtcMs(r.received_at)),
    );
    const sig = s.from_base64(
      r.signature,
      s.base64_variants.URLSAFE_NO_PADDING,
    );
    if (!s.crypto_sign_verify_detached(sig, payload, vk)) {
      receiptsValid = false;
      break;
    }
  }

  return { chainValid, receiptsValid, brokenSeq };
}

/** Re-wraps an item key from the owner's unlocked vault to a trusted contact's X25519 public key. */
export async function rewrapItemKeyForRecipient(
  wrappedItemKeyB64u: string,
  ownerKeys: UnlockedVaultKeys,
  recipientPublicKeyB64u: string,
): Promise<string> {
  const s = await getSodium();
  const wrapped = await fromB64u(wrappedItemKeyB64u);
  const recipientPk = await fromB64u(recipientPublicKeyB64u);
  const itemKey = s.crypto_box_seal_open(wrapped, ownerKeys.publicKey, ownerKeys.privateKey);
  const rewrapped = s.crypto_box_seal(itemKey, recipientPk);
  return toB64u(rewrapped);
}
