import type {
  BackendLang,
  CodeRegisterOut,
  ConsentPurpose,
  ConsentsOut,
  KeyBagIn,
  KeyBagOut,
  MeOut,
  SessionOut,
} from "@/types";
import { apiRequest } from "./client";

export interface OtpRequestPayload {
  phone: string;
  language?: BackendLang;
}

export interface OtpVerifyPayload {
  phone: string;
  code: string;
}

export interface CodeRegisterPayload {
  secret: string;
  language?: BackendLang;
}

export interface CodeLoginPayload {
  account_code: string;
  secret: string;
}

export interface TelegramLoginPayload {
  id: number;
  auth_date: number;
  hash: string;
  first_name?: string;
  last_name?: string;
  username?: string;
  photo_url?: string;
}

export async function requestOtp(
  payload: OtpRequestPayload,
): Promise<{ sent: boolean; expires_in: number }> {
  return apiRequest<{ sent: boolean; expires_in: number }>("/auth/otp/request", {
    method: "POST",
    body: JSON.stringify({ language: "en", ...payload }),
  });
}

export async function verifyOtp(payload: OtpVerifyPayload): Promise<MeOut> {
  return apiRequest<MeOut>("/auth/otp/verify", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function registerWithCode(
  payload: CodeRegisterPayload,
): Promise<CodeRegisterOut> {
  return apiRequest<CodeRegisterOut>("/auth/code/register", {
    method: "POST",
    body: JSON.stringify({ language: "en", ...payload }),
  });
}

export async function loginWithCode(payload: CodeLoginPayload): Promise<MeOut> {
  return apiRequest<MeOut>("/auth/code/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function loginWithTelegram(
  payload: TelegramLoginPayload,
): Promise<MeOut> {
  return apiRequest<MeOut>("/auth/telegram", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getDevOutbox(): Promise<Array<{ to: string; text: string }>> {
  return apiRequest<Array<{ to: string; text: string }>>("/dev/outbox");
}

export async function getMe(): Promise<MeOut> {
  return apiRequest<MeOut>("/me");
}

export async function updateMe(patch: {
  pseudonym?: string;
  language?: BackendLang;
}): Promise<MeOut> {
  return apiRequest<MeOut>("/me", {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export async function deleteAccount(): Promise<void> {
  return apiRequest<void>("/me", {
    method: "DELETE",
    body: JSON.stringify({ confirm: true }),
  });
}

export async function listSessions(): Promise<SessionOut[]> {
  return apiRequest<SessionOut[]>("/me/sessions");
}

export async function revokeSession(sessionId: string): Promise<void> {
  return apiRequest<void>(`/me/sessions/${sessionId}`, { method: "DELETE" });
}

export async function getKeyBag(): Promise<KeyBagOut> {
  return apiRequest<KeyBagOut>("/me/keybag");
}

export async function putKeyBag(payload: KeyBagIn): Promise<KeyBagOut> {
  return apiRequest<KeyBagOut>("/me/keybag", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function getConsents(): Promise<ConsentsOut> {
  return apiRequest<ConsentsOut>("/me/consents");
}

export async function setConsent(
  purpose: ConsentPurpose,
  granted: boolean,
): Promise<ConsentsOut> {
  return apiRequest<ConsentsOut>("/me/consents", {
    method: "POST",
    body: JSON.stringify({ purpose, granted }),
  });
}

export async function logout(): Promise<void> {
  return apiRequest<void>("/auth/logout", { method: "POST" });
}

export async function logoutAll(): Promise<void> {
  return apiRequest<void>("/auth/logout-all", { method: "POST" });
}

export async function panicLogout(): Promise<void> {
  return apiRequest<void>("/auth/panic", { method: "POST" });
}
