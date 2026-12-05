import type { components } from "./schema";
import { apiRequest } from "./client";

export type ChatOut = components["schemas"]["ChatOut"];
export type ChatTurn = components["schemas"]["TurnIn"];

/**
 * Safety assistant (FR-AST, AI_SPEC 15). The server keeps nothing: the recent turns live in this
 * page's memory only and are sent with each question (FR-AST-7).
 */
export async function askAssistant(body: {
  message: string;
  history: ChatTurn[];
  lang?: string;
}): Promise<ChatOut> {
  return apiRequest<ChatOut>("/assistant/chat", {
    method: "POST",
    body: JSON.stringify(body),
  });
}
