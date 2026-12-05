import { LOCALE_STORAGE_KEY } from "@/lib/i18n/config";

export interface ProblemDetails {
  type?: string;
  title?: string;
  status?: number;
  code?: string;
  detail?: string;
  request_id?: string;
  retry_after?: number;
  purpose?: string;
  errors?: Array<{ loc: Array<string | number>; type: string }>;
}

export interface ApiRequestOptions extends RequestInit {
  token?: string;
  skipRefresh?: boolean;
}

export class ApiError extends Error {
  status: number;
  code: string;
  detail?: string;
  requestId?: string;
  retryAfter?: number;
  purpose?: string;
  details?: unknown;

  constructor(message: string, status: number, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.details = details;
    if (details && typeof details === "object") {
      const p = details as ProblemDetails;
      this.code = p.code ?? `http_${status}`;
      this.detail = p.detail;
      this.requestId = p.request_id;
      this.retryAfter = p.retry_after;
      this.purpose = p.purpose;
    } else {
      this.code = `http_${status}`;
    }
  }
}

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "/api/v1";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);
const CSRF_COOKIE_NAME = "zagol_csrf";
const CSRF_HEADER_NAME = "X-CSRF-Token";

const NO_REFRESH_PATHS = new Set([
  "/auth/refresh",
  "/auth/otp/request",
  "/auth/otp/verify",
  "/auth/code/register",
  "/auth/code/login",
  "/auth/telegram",
]);

function readCookie(name: string): string | undefined {
  if (typeof document === "undefined") return undefined;
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = document.cookie.match(new RegExp(`(?:^|;\\s*)${escaped}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : undefined;
}

function readPreferredLang(): string {
  if (typeof window === "undefined") return "en";
  try {
    return window.localStorage.getItem(LOCALE_STORAGE_KEY) ?? "en";
  } catch {
    return "en";
  }
}

// Single-flight refresh lock (CRYPTO_CONTRACT §1: parallel refreshes revoke the session).
let refreshInFlight: Promise<boolean> | null = null;

async function refreshSessionOnce(): Promise<boolean> {
  if (refreshInFlight) return refreshInFlight;

  refreshInFlight = (async () => {
    try {
      const csrf = readCookie(CSRF_COOKIE_NAME);
      const res = await fetch(`${API_BASE_URL}/auth/refresh`, {
        method: "POST",
        credentials: "include",
        headers: csrf ? { [CSRF_HEADER_NAME]: csrf } : {},
      });
      return res.ok;
    } catch {
      return false;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

async function rawFetch(
  path: string,
  options: ApiRequestOptions = {},
): Promise<Response> {
  const { token, headers, skipRefresh, ...rest } = options;
  const method = (rest.method ?? "GET").toUpperCase();
  const body = rest.body;
  const isMultipartOrBinary =
    typeof FormData !== "undefined" &&
    (body instanceof FormData ||
      body instanceof Blob ||
      body instanceof ArrayBuffer ||
      ArrayBuffer.isView(body));

  const requestHeaders: Record<string, string> = {
    "Accept-Language": readPreferredLang(),
    ...(isMultipartOrBinary ? {} : { "Content-Type": "application/json" }),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(headers as Record<string, string> | undefined),
  };

  if (!SAFE_METHODS.has(method)) {
    const csrf = readCookie(CSRF_COOKIE_NAME);
    if (csrf) {
      requestHeaders[CSRF_HEADER_NAME] = csrf;
    }
  }

  const doFetch = () =>
    fetch(`${API_BASE_URL}${path}`, {
      ...rest,
      method,
      credentials: "include",
      headers: requestHeaders,
    });

  let response = await doFetch();

  if (
    response.status === 401 &&
    !skipRefresh &&
    !NO_REFRESH_PATHS.has(path)
  ) {
    const refreshed = await refreshSessionOnce();
    if (refreshed) {
      if (!SAFE_METHODS.has(method)) {
        const nextCsrf = readCookie(CSRF_COOKIE_NAME);
        if (nextCsrf) requestHeaders[CSRF_HEADER_NAME] = nextCsrf;
      }
      response = await doFetch();
    }
  }

  if (!response.ok) {
    let details: unknown;
    try {
      details = await response.json();
    } catch {
      try {
        details = await response.text();
      } catch {
        details = undefined;
      }
    }
    const code =
      details && typeof details === "object" && "code" in details
        ? String((details as ProblemDetails).code)
        : `http_${response.status}`;
    const detailMsg =
      details && typeof details === "object" && "detail" in details
        ? (details as ProblemDetails).detail
        : undefined;
    throw new ApiError(
      detailMsg || `API error (${response.status}: ${code})`,
      response.status,
      details,
    );
  }

  return response;
}

export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const response = await rawFetch(path, options);
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export async function apiBlob(
  path: string,
  options: ApiRequestOptions = {},
): Promise<Uint8Array> {
  const response = await rawFetch(path, options);
  const buffer = await response.arrayBuffer();
  return new Uint8Array(buffer);
}

export async function apiBlobWithHeaders(
  path: string,
  options: ApiRequestOptions = {},
): Promise<{ bytes: Uint8Array; headers: Headers }> {
  const response = await rawFetch(path, options);
  const buffer = await response.arrayBuffer();
  return { bytes: new Uint8Array(buffer), headers: response.headers };
}

export async function apiUploadOctet(
  path: string,
  bytes: Uint8Array,
  method: "PUT" | "POST" = "PUT",
): Promise<void> {
  const copy = new Uint8Array(bytes.byteLength);
  copy.set(bytes);
  await rawFetch(path, {
    method,
    headers: { "Content-Type": "application/octet-stream" },
    body: copy.buffer,
  });
}
