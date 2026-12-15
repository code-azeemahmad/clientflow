/** RFC 6238 TOTP (SHA-1, 6 digits, 30 s), as authenticator apps compute it. Test-only. */
import { createHmac } from "node:crypto";

const STEP_MS = 30_000;
/** Closer than this to the end of a step, wait for the next one (slow CI, clock skew). */
const MIN_MS_LEFT = 5_000;

const BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

function base32Decode(input: string): Buffer {
  const clean = input.replace(/[\s=]/g, "").toUpperCase();
  let bits = "";
  for (const char of clean) {
    const value = BASE32.indexOf(char);
    if (value === -1) throw new Error("Not a base32 secret");
    bits += value.toString(2).padStart(5, "0");
  }
  const bytes = bits.match(/.{8}/g) ?? [];
  return Buffer.from(bytes.map((byte) => Number.parseInt(byte, 2)));
}

export function totp(secret: string, now = Date.now()): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(now / STEP_MS)));
  const digest = createHmac("sha1", base32Decode(secret))
    .update(counter)
    .digest();
  const offset = (digest.at(-1) ?? 0) & 0xf;
  const code = (digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000;
  return code.toString().padStart(6, "0");
}

/** A code with at least a few seconds of its step left, so it is still current when sent. */
export async function freshTotp(secret: string): Promise<string> {
  const left = STEP_MS - (Date.now() % STEP_MS);
  if (left < MIN_MS_LEFT) {
    await new Promise((resolve) => setTimeout(resolve, left + 100));
  }
  return totp(secret);
}
