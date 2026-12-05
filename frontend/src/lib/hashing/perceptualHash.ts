/**
 * Client-side perceptual hashing (64-bit dHash) and SHA-256 fingerprinting.
 * Images are processed entirely in browser memory and never uploaded raw.
 */

export async function computeFileSha256(file: Blob): Promise<string> {
  const buffer = await file.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export async function computePerceptualHash(file: Blob): Promise<string> {
  const bitmap = await createImageBitmap(file);
  const width = 9;
  const height = 8;

  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;

  const ctx = canvas.getContext("2d");
  if (!ctx) {
    bitmap.close();
    throw new Error("Canvas 2D context is unavailable");
  }

  ctx.drawImage(bitmap, 0, 0, width, height);
  bitmap.close();

  const { data } = ctx.getImageData(0, 0, width, height);
  const grayscale: number[] = [];

  for (let i = 0; i < data.length; i += 4) {
    const lum = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
    grayscale.push(lum);
  }

  let bits = "";
  for (let row = 0; row < height; row += 1) {
    for (let col = 0; col < height; col += 1) {
      const left = grayscale[row * width + col];
      const right = grayscale[row * width + col + 1];
      bits += left > right ? "1" : "0";
    }
  }

  let hex = "";
  for (let i = 0; i < bits.length; i += 4) {
    hex += parseInt(bits.slice(i, i + 4), 2).toString(16);
  }

  return hex;
}

export function hammingDistanceHex(hashA: string, hashB: string): number {
  if (hashA.length !== hashB.length) {
    throw new Error("Hashes must have equal length");
  }
  let distance = 0;
  for (let i = 0; i < hashA.length; i += 1) {
    const xor = parseInt(hashA[i], 16) ^ parseInt(hashB[i], 16);
    distance += xor.toString(2).replace(/0/g, "").length;
  }
  return distance;
}
