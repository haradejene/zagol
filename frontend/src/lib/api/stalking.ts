import type { QuestionsOut, StalkingEvalIn, StalkingEvalOut } from "@/types";
import { apiRequest } from "./client";

/** Fetches localized stalking check-up questions (stateless, no device scanning). */
export async function getStalkingQuestions(lang?: string): Promise<QuestionsOut> {
  const query = lang ? `?lang=${encodeURIComponent(lang)}` : "";
  return apiRequest<QuestionsOut>(`/stalking/questions${query}`);
}

/** Evaluates yes/no answers deterministically and returns ranked actions + safe-order warning. */
export async function evaluateStalking(payload: StalkingEvalIn): Promise<StalkingEvalOut> {
  return apiRequest<StalkingEvalOut>("/stalking/evaluate", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
