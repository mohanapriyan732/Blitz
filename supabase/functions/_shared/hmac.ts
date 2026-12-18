// Shared HMAC-SHA256 dispatch signing for Supabase Edge Functions.
// Canonical body: JSON with sorted keys, compact separators, UTF-8.

export interface DispatchHeaders {
  "X-Dispatch-Timestamp": string;
  "X-Dispatch-Nonce": string;
  "X-Dispatch-Body-Digest": string;
  "X-Dispatch-Signature": string;
  "Content-Type": string;
  "X-Worker-Id"?: string;
}

function canonicalJson(value: unknown): string {
  if (value === null || typeof value !== "object") {
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return `[${value.map(canonicalJson).join(",")}]`;
  }
  const object = value as Record<string, unknown>;
  const keys = Object.keys(object).sort();
  return `{${keys
    .filter((key) => object[key] !== undefined)
    .map((key) => `${JSON.stringify(key)}:${canonicalJson(object[key])}`)
    .join(",")}}`;
}

export function canonicalBody(payload: unknown): Uint8Array {
  return new TextEncoder().encode(canonicalJson(payload ?? {}));
}

async function sha256Hex(data: Uint8Array): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", data as BufferSource);
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

async function hmacHex(secret: string, base: string): Promise<string> {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const signature = await crypto.subtle.sign(
    "HMAC",
    key,
    new TextEncoder().encode(base),
  );
  return Array.from(new Uint8Array(signature))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

export function signatureBase(
  method: string,
  path: string,
  timestamp: number,
  nonce: string,
  digest: string,
): string {
  return `${method.toUpperCase()}\n${path}\n${timestamp}\n${nonce}\n${digest}`;
}

export async function signDispatch(
  secret: string,
  path: string,
  payload: unknown,
  nonce: string,
  timestamp: number = Math.floor(Date.now() / 1000),
  method: string = "POST",
): Promise<DispatchHeaders> {
  if (!secret) throw new Error("INTERNAL_DISPATCH_SECRET is not configured");
  const body = canonicalBody(payload);
  const digest = await sha256Hex(body);
  const signature = await hmacHex(
    secret,
    signatureBase(method, path, timestamp, nonce, digest),
  );
  return {
    "X-Dispatch-Timestamp": String(timestamp),
    "X-Dispatch-Nonce": nonce,
    "X-Dispatch-Body-Digest": digest,
    "X-Dispatch-Signature": signature,
    "Content-Type": "application/json",
  };
}

export function newNonce(): string {
  return crypto.randomUUID().replaceAll("-", "");
}
