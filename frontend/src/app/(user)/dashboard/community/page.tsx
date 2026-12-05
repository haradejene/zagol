"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  Ban,
  Flag,
  MessageCircle,
  MoreHorizontal,
  Send,
  ShieldCheck,
  Trash2,
  Users,
} from "lucide-react";
import {
  ApiError,
  deleteCommunityMemberAction,
  deleteCommunityMessage,
  getCommunityAccess,
  joinCommunity,
  listCommunityMemberActions,
  listCommunityMessages,
  reportCommunityMessage,
  sendCommunityMessage,
  setCommunityMemberAction,
} from "@/lib/api";
import type {
  CommunityAccess,
  CommunityMemberAction,
  CommunityMessage,
  CommunityRoomId,
} from "@/types";
import { Badge, Button, Card } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";

type AccessDenial = "login" | "verification";
type ReportReason = "harassment" | "privacy" | "unsafe_advice" | "other";

const REPORT_REASONS: { value: ReportReason; label: string }[] = [
  { value: "harassment", label: "Harassment or bullying" },
  { value: "privacy", label: "Personal or identifying information" },
  { value: "unsafe_advice", label: "Unsafe or harmful advice" },
  { value: "other", label: "Something else" },
];

function messageTime(value: string, locale: string): string {
  return new Date(value).toLocaleTimeString(locale, {
    hour: "numeric",
    minute: "2-digit",
  });
}

export default function CommunityPage() {
  const { locale } = useLocale();
  const [access, setAccess] = useState<CommunityAccess | null>(null);
  const [accessDenial, setAccessDenial] = useState<AccessDenial | null>(null);
  const [selectedRoom, setSelectedRoom] = useState<CommunityRoomId>("support");
  const [acceptedRules, setAcceptedRules] = useState(false);
  const [messages, setMessages] = useState<CommunityMessage[]>([]);
  const [memberActions, setMemberActions] = useState<CommunityMemberAction[]>([]);
  const [messageText, setMessageText] = useState("");
  const [reportingId, setReportingId] = useState<string | null>(null);
  const [reportReason, setReportReason] = useState<ReportReason>("privacy");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const endOfMessagesRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let active = true;
    getCommunityAccess()
      .then((result) => {
        if (active) setAccess(result);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        if (reason instanceof ApiError && reason.status === 401) {
          setAccessDenial("login");
        } else if (
          reason instanceof ApiError &&
          reason.code === "verification_required"
        ) {
          setAccessDenial("verification");
        } else {
          setError(
            reason instanceof Error
              ? reason.message
              : "We could not load community access. Please try again.",
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const refreshRoom = useCallback(async () => {
    const [nextMessages, nextActions] = await Promise.all([
      listCommunityMessages(selectedRoom),
      listCommunityMemberActions(selectedRoom),
    ]);
    setMessages(nextMessages);
    setMemberActions(nextActions);
  }, [selectedRoom]);

  useEffect(() => {
    if (!access?.joined) return;
    let active = true;
    const load = async () => {
      try {
        const [nextMessages, nextActions] = await Promise.all([
          listCommunityMessages(selectedRoom),
          listCommunityMemberActions(selectedRoom),
        ]);
        if (active) {
          setMessages(nextMessages);
          setMemberActions(nextActions);
          setError(null);
        }
      } catch (reason) {
        if (active) {
          setError(
            reason instanceof Error
              ? reason.message
              : "Messages could not be refreshed. Try again.",
          );
        }
      }
    };
    void load();
    const interval = window.setInterval(() => void load(), 15_000);
    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, [access?.joined, selectedRoom]);

  useEffect(() => {
    endOfMessagesRef.current?.scrollIntoView({
      behavior: "smooth",
      block: "end",
    });
  }, [messages.length]);

  async function handleJoin() {
    if (!access || !acceptedRules) return;
    setBusy(true);
    setError(null);
    try {
      await joinCommunity(access.rules_version);
      setAccess({ ...access, joined: true });
      setNotice("You joined the community. Messages refresh automatically.");
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "We could not join the community. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleSend(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = messageText.trim();
    if (!body || busy) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const created = await sendCommunityMessage(selectedRoom, body);
      setMessages((current) => [...current, created]);
      setMessageText("");
      setNotice("Message sent.");
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Your message was not sent. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(message: CommunityMessage) {
    setBusy(true);
    setError(null);
    try {
      await deleteCommunityMessage(message.id);
      setMessages((current) =>
        current.map((item) =>
          item.id === message.id
            ? { ...item, body: null, status: "deleted" }
            : item,
        ),
      );
      setNotice(
        "Your message was removed. If it has a pending report, moderators may retain its text until review is complete.",
      );
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Your message could not be deleted. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleReport(messageId: string) {
    setBusy(true);
    setError(null);
    try {
      await reportCommunityMessage(messageId, reportReason);
      setReportingId(null);
      setNotice("Your report was sent to the moderation team.");
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Your report could not be sent. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleMemberAction(
    message: CommunityMessage,
    action: "mute" | "block",
  ) {
    setBusy(true);
    setError(null);
    try {
      await setCommunityMemberAction(message.id, action, true);
      await refreshRoom();
      setNotice(
        action === "mute"
          ? "This member's messages are now hidden in this room."
          : "This member is blocked in this room. Direct messages are disabled for everyone.",
      );
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "This member could not be hidden. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleUndoAction(actionId: string) {
    setBusy(true);
    setError(null);
    try {
      await deleteCommunityMemberAction(actionId);
      await refreshRoom();
      setNotice("The member's messages are visible again in this room.");
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "This preference could not be changed. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  function handleComposerKeyDown(
    event: React.KeyboardEvent<HTMLTextAreaElement>,
  ) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  if (loading) {
    return (
      <div className="mx-auto max-w-3xl py-8" role="status">
        <p className="text-sm text-ink-muted">Loading community access…</p>
      </div>
    );
  }

  if (accessDenial) {
    const verified = accessDenial === "verification";
    return (
      <div className="mx-auto max-w-2xl space-y-5 py-6">
        <Badge tone="pink">Verified-member community</Badge>
        <Card className="space-y-4">
          <div className="flex items-start gap-3">
            <ShieldCheck className="mt-1 shrink-0 text-emerald" aria-hidden="true" />
            <div>
              <h1 className="text-xl font-bold text-ink-strong">
                {verified ? "Verification is needed to join" : "Sign in to continue"}
              </h1>
              <p className="mt-2 text-sm leading-relaxed text-ink-muted">
                {verified
                  ? "Community rooms are limited to Tier 2 verified members. Your private safety tools remain available without this step."
                  : "Sign in to see whether your account can join the verified-member community."}
              </p>
            </div>
          </div>
          <Link
            href={verified ? "/dashboard/verification" : "/login"}
            className="inline-flex min-h-11 items-center rounded-xl bg-emerald px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald"
          >
            {verified ? "Review verification options" : "Sign in"}
          </Link>
        </Card>
      </div>
    );
  }

  if (!access) {
    return (
      <div className="mx-auto max-w-2xl space-y-4 py-6">
        <h1 className="text-2xl font-bold text-ink-strong">Community</h1>
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        <Button variant="secondary" onClick={() => window.location.reload()}>
          Try again
        </Button>
      </div>
    );
  }

  if (access.suspended) {
    return (
      <div className="mx-auto max-w-2xl py-6">
        <Card className="space-y-2">
          <h1 className="text-xl font-bold text-ink-strong">
            Community access is paused
          </h1>
          <p className="text-sm leading-relaxed text-ink-muted">
            Your account cannot read or send community messages right now. If
            you believe this is a mistake, contact the support team.
          </p>
        </Card>
      </div>
    );
  }

  if (!access.joined) {
    return (
      <div className="mx-auto max-w-3xl space-y-5 py-4">
        <div>
          <Badge tone="pink">
            <Users size={13} aria-hidden="true" /> Tier 2 members
          </Badge>
          <h1 className="mt-2 text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
            Join the community
          </h1>
          <p className="mt-2 max-w-2xl text-sm leading-relaxed text-ink-muted">
            Choose a topic room and share general support. Before joining,
            please understand who can see your messages and how long they stay.
          </p>
        </div>
        <Card className="space-y-4">
          <h2 className="text-lg font-semibold text-ink-strong">
            Important to know
          </h2>
          <ul className="space-y-3">
            {access.rules.map((rule) => (
              <li key={rule} className="flex gap-3 text-sm leading-relaxed text-ink-muted">
                <ShieldCheck
                  size={18}
                  className="mt-0.5 shrink-0 text-emerald"
                  aria-hidden="true"
                />
                <span>{rule}</span>
              </li>
            ))}
          </ul>
          <label className="flex items-start gap-3 rounded-xl border border-line p-3 text-sm text-ink-strong">
            <input
              type="checkbox"
              className="mt-1 size-4 accent-emerald"
              checked={acceptedRules}
              onChange={(event) => setAcceptedRules(event.target.checked)}
            />
            <span>I have read these rules and understand how messages are handled.</span>
          </label>
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
          <Button
            variant="primary"
            className="w-full sm:w-auto"
            disabled={!acceptedRules || busy}
            onClick={() => void handleJoin()}
          >
            {busy ? "Joining…" : "Accept rules and join"}
          </Button>
        </Card>
      </div>
    );
  }

  const room = access.rooms.find((item) => item.id === selectedRoom);

  return (
    <div className="mx-auto max-w-6xl space-y-5 py-2">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <MessageCircle size={22} className="text-pink" aria-hidden="true" />
            <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
              Community
            </h1>
          </div>
          <p className="mt-1 max-w-2xl text-sm leading-relaxed text-ink-muted">
            Room-scoped aliases keep your display name separate between topics.
            Messages are visible to members and moderators, not private chats.
          </p>
        </div>
        <Badge tone="emerald">Verified members</Badge>
      </header>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-danger/20 bg-danger-soft px-4 py-3 text-sm text-danger"
        >
          {error}
        </div>
      )}
      {notice && (
        <div
          role="status"
          className="rounded-xl border border-emerald/20 bg-emerald-soft/50 px-4 py-3 text-sm text-ink-strong"
        >
          {notice}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[250px_minmax(0,1fr)]">
        <aside aria-label="Community rooms">
          <Card className="space-y-3">
            <h2 className="text-sm font-bold uppercase tracking-wide text-ink-muted">
              Topic rooms
            </h2>
            <nav className="flex gap-2 overflow-x-auto lg:flex-col">
              {access.rooms.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  aria-pressed={selectedRoom === item.id}
                  onClick={() => {
                    setSelectedRoom(item.id);
                    setMessages([]);
                    setMemberActions([]);
                    setNotice(null);
                    setError(null);
                    setReportingId(null);
                  }}
                  className={`min-h-12 min-w-40 rounded-xl px-3 py-2 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald lg:min-w-0 ${
                    selectedRoom === item.id
                      ? "bg-emerald-soft text-ink-strong"
                      : "bg-cream-subtle text-ink-muted hover:bg-cream"
                  }`}
                >
                  <span className="block text-sm font-semibold">{item.title}</span>
                  <span className="mt-0.5 block text-xs">{item.description}</span>
                </button>
              ))}
            </nav>
          </Card>

          {memberActions.length > 0 && (
            <Card className="mt-4 space-y-3">
              <h2 className="text-sm font-semibold text-ink-strong">
                Hidden in this room
              </h2>
              <ul className="space-y-2">
                {memberActions.map((action) => (
                  <li
                    key={action.id}
                    className="flex items-center justify-between gap-2 text-sm"
                  >
                    <span className="text-ink-muted">
                      {action.member_alias} · {action.action}
                    </span>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleUndoAction(action.id)}
                      className="min-h-11 rounded-lg px-2 font-semibold text-emerald hover:bg-emerald-soft focus-visible:outline-2 focus-visible:outline-emerald"
                    >
                      Undo
                    </button>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </aside>

        <section
          className="flex min-h-[min(72vh,720px)] flex-col overflow-hidden rounded-2xl border border-line bg-white shadow-sm"
          aria-label={`${room?.title ?? "Community"} chat`}
        >
          <div className="border-b border-line bg-cream-light px-4 py-3 sm:px-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="font-bold text-ink-strong">{room?.title}</h2>
                <p className="text-xs text-ink-muted">
                  Messages refresh automatically · no direct messages
                </p>
              </div>
              <Badge tone="pink">Deletes after 30 days</Badge>
            </div>
          </div>

          <div className="flex items-start gap-2 border-b border-amber/20 bg-amber-soft/40 px-4 py-3 text-xs leading-relaxed text-ink-strong sm:px-5">
            <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
            <p>
              Do not post real names, phone numbers, exact locations, screenshots,
              or details that could identify you or someone else. Messages are
              stored as text and can be read by authorized moderators.
            </p>
          </div>

          <div
            className="flex-1 space-y-4 overflow-y-auto bg-cream/30 px-3 py-4 sm:px-5"
            aria-live="off"
            aria-label="Chat messages"
          >
            {messages.length === 0 ? (
              <div className="mx-auto mt-10 max-w-sm text-center">
                <MessageCircle
                  size={28}
                  className="mx-auto text-ink-faint"
                  aria-hidden="true"
                />
                <p className="mt-3 font-semibold text-ink-strong">
                  This room is ready when you are
                </p>
                <p className="mt-1 text-sm leading-relaxed text-ink-muted">
                  Share a general question or a supportive message. Keep
                  identifying details out of the conversation.
                </p>
              </div>
            ) : (
              messages.map((message) => (
                <article
                  key={message.id}
                  className={`flex ${message.is_mine ? "justify-end" : "justify-start"}`}
                >
                  <div
                    className={`w-fit max-w-[88%] rounded-2xl px-3.5 py-3 shadow-sm sm:max-w-[76%] ${
                      message.is_mine
                        ? "rounded-br-md bg-emerald-soft/80"
                        : "rounded-bl-md border border-line bg-white"
                    }`}
                  >
                    <div className="mb-1 flex items-center justify-between gap-5">
                      <p className="text-xs font-bold text-ink-strong">
                        {message.author_alias}
                        {message.is_mine && (
                          <span className="ml-1 font-normal text-ink-muted">(you)</span>
                        )}
                      </p>
                      <div className="flex items-center gap-1">
                        <time
                          dateTime={message.created_at}
                          className="text-[11px] text-ink-muted"
                        >
                          {messageTime(message.created_at, locale)}
                        </time>
                        {message.status === "visible" && (
                          <details className="relative">
                            <summary
                              aria-label={`Actions for message from ${message.author_alias}`}
                              className="flex size-9 cursor-pointer list-none items-center justify-center rounded-full text-ink-muted hover:bg-cream focus-visible:outline-2 focus-visible:outline-emerald [&::-webkit-details-marker]:hidden"
                            >
                              <MoreHorizontal size={17} aria-hidden="true" />
                            </summary>
                            <div className="absolute right-0 z-10 mt-1 flex min-w-40 flex-col rounded-xl border border-line bg-white p-1 shadow-lg">
                              {message.is_mine ? (
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => void handleDelete(message)}
                                  className="flex min-h-11 items-center gap-2 rounded-lg px-3 text-left text-sm text-danger hover:bg-danger-soft"
                                >
                                  <Trash2 size={15} aria-hidden="true" />
                                  Delete message
                                </button>
                              ) : (
                                <>
                                  <button
                                    type="button"
                                    onClick={() => setReportingId(message.id)}
                                    className="flex min-h-11 items-center gap-2 rounded-lg px-3 text-left text-sm text-ink-strong hover:bg-cream"
                                  >
                                    <Flag size={15} aria-hidden="true" />
                                    Report
                                  </button>
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => void handleMemberAction(message, "mute")}
                                    className="flex min-h-11 items-center gap-2 rounded-lg px-3 text-left text-sm text-ink-strong hover:bg-cream"
                                  >
                                    <MoreHorizontal size={15} aria-hidden="true" />
                                    Mute in this room
                                  </button>
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => void handleMemberAction(message, "block")}
                                    className="flex min-h-11 items-center gap-2 rounded-lg px-3 text-left text-sm text-ink-strong hover:bg-cream"
                                  >
                                    <Ban size={15} aria-hidden="true" />
                                    Block in this room
                                  </button>
                                </>
                              )}
                            </div>
                          </details>
                        )}
                      </div>
                    </div>
                    {message.status === "visible" ? (
                      <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-ink-strong">
                        {message.body}
                      </p>
                    ) : (
                      <p className="text-sm italic text-ink-muted">
                        {message.status === "deleted"
                          ? "This message was deleted."
                          : "A moderator removed this message."}
                      </p>
                    )}
                    {reportingId === message.id && (
                      <div className="mt-3 rounded-xl border border-line bg-cream-light p-3">
                        <label
                          htmlFor={`report-reason-${message.id}`}
                          className="mb-1.5 block text-xs font-semibold text-ink-strong"
                        >
                          Why are you reporting this?
                        </label>
                        <select
                          id={`report-reason-${message.id}`}
                          value={reportReason}
                          onChange={(event) => {
                            const selected = REPORT_REASONS.find(
                              (reason) => reason.value === event.target.value,
                            );
                            if (selected) setReportReason(selected.value);
                          }}
                          className="min-h-11 w-full rounded-lg border border-line-strong bg-white px-3 text-sm text-ink-strong"
                        >
                          {REPORT_REASONS.map((reason) => (
                            <option key={reason.value} value={reason.value}>
                              {reason.label}
                            </option>
                          ))}
                        </select>
                        <div className="mt-2 flex gap-2">
                          <Button
                            size="sm"
                            variant="primary"
                            disabled={busy}
                            onClick={() => void handleReport(message.id)}
                          >
                            Send report
                          </Button>
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => setReportingId(null)}
                          >
                            Cancel
                          </Button>
                        </div>
                      </div>
                    )}
                  </div>
                </article>
              ))
            )}
            <div ref={endOfMessagesRef} />
          </div>

          <form
            onSubmit={(event) => void handleSend(event)}
            className="border-t border-line bg-white p-3 sm:p-4"
          >
            <label htmlFor="community-message" className="sr-only">
              Write a message to {room?.title}
            </label>
            <div className="flex items-end gap-2">
              <textarea
                id="community-message"
                rows={2}
                maxLength={2000}
                value={messageText}
                onChange={(event) => setMessageText(event.target.value)}
                onKeyDown={handleComposerKeyDown}
                placeholder="Write a supportive message…"
                className="min-h-12 flex-1 resize-y rounded-xl border border-line-strong bg-cream-light px-3.5 py-3 text-base text-ink-strong placeholder:text-ink-faint focus:border-emerald focus:outline-none focus:ring-2 focus:ring-emerald/20"
              />
              <Button
                type="submit"
                variant="primary"
                disabled={busy || !messageText.trim()}
                aria-label="Send message"
                className="min-h-12 min-w-12 px-3"
              >
                <Send size={17} aria-hidden="true" />
              </Button>
            </div>
            <div className="mt-1.5 flex items-center justify-between gap-2 text-[11px] text-ink-muted">
              <span>Enter to send · Shift+Enter for a new line</span>
              <span>{messageText.length}/2000</span>
            </div>
          </form>
        </section>
      </div>
    </div>
  );
}
