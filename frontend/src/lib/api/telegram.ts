import type { components } from "./schema";
import { apiRequest } from "./client";

export type TelegramStatusOut = components["schemas"]["TelegramStatusOut"];
export type LinkCodeOut = components["schemas"]["LinkCodeOut"];

/** Linked or not (K2). The server never returns her Telegram id. */
export async function getTelegramStatus(): Promise<TelegramStatusOut> {
  return apiRequest<TelegramStatusOut>("/telegram/status");
}

/** One-time code she sends to the bot as `/start <code>` (FR-TG-1, valid 10 minutes). */
export async function createTelegramLinkCode(): Promise<LinkCodeOut> {
  return apiRequest<LinkCodeOut>("/telegram/link-code", { method: "POST" });
}

export async function unlinkTelegram(): Promise<{ unlinked: number }> {
  return apiRequest<{ unlinked: number }>("/telegram/unlink", { method: "POST" });
}
