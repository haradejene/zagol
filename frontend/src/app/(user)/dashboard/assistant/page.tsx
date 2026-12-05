"use client";

import { useEffect, useRef, useState } from "react";
import { HelplineStrip } from "@/components/safety/HelplineStrip";
import { Button, Card } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import { askAssistant, type ChatOut, type ChatTurn } from "@/lib/api/assistant";
import { loadTemplates, templateText, type TemplatePack } from "@/lib/content";

/** Same limit as the backend (MAX_TURNS): older turns are dropped from what is sent. */
const MAX_TURNS = 10;

interface ChatMessage {
  id: number;
  sender: "user" | "assistant";
  text: string;
  reply?: ChatOut;
  failed?: boolean;
}

// Locale keys.
const QUICK_PROMPTS = ["ast.prompt1", "ast.prompt2", "ast.prompt3"];

/**
 * Safety assistant (F8). The conversation lives in this page's memory only: nothing is stored on
 * the phone or on the server, and leaving the page or "Clear chat" forgets it (FR-AST-7).
 */
export default function AssistantPage() {
  const { locale, t } = useLocale();
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const nextId = useRef(1);
  const endRef = useRef<HTMLDivElement>(null);

  const [packs, setPacks] = useState<{ own: TemplatePack; en: TemplatePack } | null>(null);
  useEffect(() => {
    Promise.all([loadTemplates(locale), loadTemplates("en")])
      .then(([own, en]) => setPacks({ own, en }))
      .catch(() => setPacks(null));
  }, [locale]);
  const say = (key: string, fallback: string) =>
    (packs && templateText(packs.own, packs.en, "assistant", key)?.text) || fallback;

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages.length]);

  async function send(text: string) {
    const message = text.trim();
    if (!message || busy) return;
    const history: ChatTurn[] = messages
      .filter((m) => !m.failed)
      .slice(-MAX_TURNS)
      .map((m) => ({ role: m.sender, text: m.text.slice(0, 2000) }));
    const userMsg: ChatMessage = { id: nextId.current++, sender: "user", text: message };
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setBusy(true);
    try {
      const reply = await askAssistant({ message, history, lang: locale });
      setMessages((prev) => [
        ...prev,
        { id: nextId.current++, sender: "assistant", text: reply.answer, reply },
      ]);
    } catch {
      setMessages((prev) => [
        ...prev,
        {
          id: nextId.current++,
          sender: "assistant",
          failed: true,
          text: say(
            "offline",
            "The assistant needs a connection. Your evidence vault and safety guides still work offline.",
          ),
        },
      ]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
            {t("dash.nav.assistant")}
          </h1>
          <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">
            {t("ast.subtitle")}
          </p>
        </div>
        <Button variant="secondary" size="sm" onClick={() => setMessages([])} disabled={messages.length === 0}>
          {t("ast.clear")}
        </Button>
      </div>

      <HelplineStrip tone="urgent" />

      <Card className="space-y-4">
        <div
          className="custom-scrollbar max-h-[60vh] space-y-3 overflow-y-auto pr-1"
          role="log"
          aria-live="polite"
          aria-label={t("ast.conversation")}
        >
          {messages.length === 0 && (
            <p className="rounded-2xl bg-cream-subtle p-4 text-[15px] leading-relaxed text-ink-strong">
              {t("ast.empty")}
            </p>
          )}
          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`rounded-2xl p-4 text-[15px] leading-relaxed ${
                msg.sender === "user"
                  ? "ml-6 bg-pink text-white sm:ml-16"
                  : "mr-6 bg-cream-subtle text-ink-strong sm:mr-16"
              }`}
            >
              {msg.reply?.danger_protocol && (
                <div role="alert" className="mb-3 space-y-1.5 rounded-xl border border-pink/40 bg-white p-3">
                  <p className="font-semibold">{msg.reply.danger_protocol.title}</p>
                  <p>{msg.reply.danger_protocol.danger_protocol}</p>
                  <p>{msg.reply.danger_protocol.trusted_person}</p>
                  {msg.reply.danger_protocol.self_harm_support && (
                    <p>{msg.reply.danger_protocol.self_harm_support}</p>
                  )}
                  <p className="font-semibold">{msg.reply.danger_protocol.helplines}</p>
                </div>
              )}
              <p className="whitespace-pre-wrap">{msg.text}</p>
              {msg.reply && msg.reply.citations.length > 0 && (
                <div className="mt-3 border-t border-line/60 pt-2">
                  <p className="text-xs font-semibold text-ink-muted">{t("ast.sources")}</p>
                  <ul className="mt-1 space-y-0.5 text-sm">
                    {msg.reply.citations.map((c) => (
                      <li key={c.id}>
                        {c.title} <span className="text-xs text-ink-muted">({t("ast.updated", { date: c.last_updated })})</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {msg.reply?.degraded && (
                <p className="mt-2 text-xs text-ink-muted">{t("ast.degraded")}</p>
              )}
              {msg.reply?.needs_human && (
                <p className="mt-2 text-sm font-medium">
                  {t("ast.needsHuman")}
                </p>
              )}
              {msg.reply && <p className="mt-2 text-xs text-ink-muted">{msg.reply.disclaimer}</p>}
            </div>
          ))}
          {busy && (
            <p className="mr-6 rounded-2xl bg-cream-subtle p-4 text-sm text-ink-muted sm:mr-16" role="status">
              {t("ast.thinking")}
            </p>
          )}
          <div ref={endRef} />
        </div>

        <div className="flex flex-wrap gap-2">
          {QUICK_PROMPTS.map((prompt) => (
            <button
              key={prompt}
              type="button"
              disabled={busy}
              onClick={() => void send(t(prompt))}
              className="min-h-10 cursor-pointer rounded-full border border-line bg-cream-light px-3.5 py-1.5 text-left text-sm font-medium text-ink-strong transition-colors hover:bg-cream-subtle"
            >
              {t(prompt)}
            </button>
          ))}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void send(input);
          }}
          className="flex gap-2 border-t border-line/60 pt-3"
        >
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            maxLength={2000}
            aria-label={t("ast.yourQuestion")}
            placeholder={t("ast.placeholder")}
            className="h-12 flex-1 rounded-xl border border-line-strong bg-cream-light px-4 text-base text-ink-strong placeholder:text-ink-faint focus:border-emerald focus:outline-none focus:ring-2 focus:ring-emerald/20"
          />
          <Button type="submit" variant="accent" disabled={!input.trim() || busy}>
            {t("ast.send")}
          </Button>
        </form>
        <p className="text-xs text-ink-muted">
          {say("disclaimer", "I am an AI assistant. This is guidance, not legal or medical advice, and AI can be wrong.")}
        </p>
      </Card>
    </div>
  );
}
