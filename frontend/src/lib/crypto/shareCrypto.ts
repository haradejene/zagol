import { concatBytes, fromB64u, getSodium, toB64u } from "./encryption";

/**
 * Encrypts plaintext bytes with a fresh 32-byte symmetric key and wraps that key
 * separately to each recipient's X25519 public key via libsodium sealed boxes.
 */
export async function sealBytesForRecipients(
  plaintext: Uint8Array,
  recipientPublicKeys: Record<string, string>,
): Promise<{ ciphertext: Uint8Array; wrappedKeys: Record<string, string> }> {
  const s = await getSodium();
  const itemKey = s.randombytes_buf(s.crypto_secretbox_KEYBYTES);
  const nonce = s.randombytes_buf(s.crypto_secretbox_NONCEBYTES);
  const ct = s.crypto_secretbox_easy(plaintext, nonce, itemKey);
  const ciphertext = concatBytes(nonce, ct);

  const wrappedKeys: Record<string, string> = {};
  for (const [memberId, pkB64u] of Object.entries(recipientPublicKeys)) {
    const pk = await fromB64u(pkB64u);
    wrappedKeys[memberId] = await toB64u(s.crypto_box_seal(itemKey, pk));
  }
  return { ciphertext, wrappedKeys };
}

/**
 * Unwraps a shared item or thread message using the recipient's X25519 keypair.
 */
export async function openSharedBytes(
  blob: Uint8Array,
  wrappedKeyB64u: string,
  myPublicKey: Uint8Array,
  myPrivateKey: Uint8Array,
): Promise<Uint8Array> {
  const s = await getSodium();
  const wrapped = await fromB64u(wrappedKeyB64u);
  const itemKey = s.crypto_box_seal_open(wrapped, myPublicKey, myPrivateKey);
  const nonceLen = s.crypto_secretbox_NONCEBYTES;
  const nonce = blob.subarray(0, nonceLen);
  const ct = blob.subarray(nonceLen);
  return s.crypto_secretbox_open_easy(ct, nonce, itemKey);
}

/**
 * Generates an ephemeral X25519 keypair for a shared case thread, wrapping
 * the thread private key to the owner's vault public key.
 */
export async function generateThreadKeypair(ownerPublicKey: Uint8Array): Promise<{
  threadPublicKeyB64u: string;
  threadKeyWrappedB64u: string;
}> {
  const s = await getSodium();
  const kp = s.crypto_box_keypair();
  const wrapped = s.crypto_box_seal(kp.privateKey, ownerPublicKey);
  return {
    threadPublicKeyB64u: await toB64u(kp.publicKey),
    threadKeyWrappedB64u: await toB64u(wrapped),
  };
}

/** Unwraps the ephemeral thread private key using the survivor's vault keypair. */
export async function unwrapThreadPrivateKey(
  threadKeyWrappedB64u: string,
  ownerPublicKey: Uint8Array,
  ownerPrivateKey: Uint8Array,
): Promise<Uint8Array> {
  const s = await getSodium();
  const wrapped = await fromB64u(threadKeyWrappedB64u);
  return s.crypto_box_seal_open(wrapped, ownerPublicKey, ownerPrivateKey);
}

/** Encrypts a UTF-8 thread message to all recipients (and the thread public key). */
export async function sealThreadMessage(
  text: string,
  recipientPublicKeys: Record<string, string>,
): Promise<{ bodyCtB64u: string; wrappedKeys: Record<string, string> }> {
  const bytes = new TextEncoder().encode(text);
  const { ciphertext, wrappedKeys } = await sealBytesForRecipients(bytes, recipientPublicKeys);
  return {
    bodyCtB64u: await toB64u(ciphertext),
    wrappedKeys,
  };
}

/** Decrypts a base64url thread message to UTF-8 text. */
export async function openThreadMessage(
  bodyCtB64u: string,
  wrappedKeyB64u: string,
  myPublicKey: Uint8Array,
  myPrivateKey: Uint8Array,
): Promise<string> {
  const blob = await fromB64u(bodyCtB64u);
  const plain = await openSharedBytes(blob, wrappedKeyB64u, myPublicKey, myPrivateKey);
  return new TextDecoder().decode(plain);
}
