import { afterEach, describe, expect, it, vi } from "vitest";
import {
  acceptCircleInvitation,
  grantTakeover,
  inviteCircleContact,
  listCircleContacts,
  revokeCircleContact,
  revokeTakeover,
  runDangerProtocol,
  sendCircleAlert,
} from "@/lib/api/circle";

describe("trusted circle & danger protocol client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("calls circle endpoints and keeps share_location opt-in", async () => {
    const requests: Array<{ url: string; method: string; body?: string }> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      requests.push({
        url: String(input),
        method: init?.method ?? "GET",
        body: init?.body ? String(init.body) : undefined,
      });
      if (init?.method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      if (String(input).endsWith("/circle/contacts") && (!init?.method || init.method === "GET")) {
        return new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(
        JSON.stringify({
          id: "c-1",
          channel: "telegram",
          state: "pending",
          invite_token: "tok-1234567890123456",
          telegram_start_param: "circle_tok",
          telegram_link: "https://t.me/zagol_bot?start=circle_tok",
          expires_at: "2026-12-10T00:00:00Z",
          instructions: "Share this link yourself.",
          accepted: true,
          linked_account: false,
          alert_id: "a-1",
          status: "queued",
          recipients: 1,
          level: "concern",
          protocol: { title: "Danger Protocol", steps: ["Call 7711"] },
          circle_contacts: 1,
          suggest_circle_alert: true,
          alert: null,
          auto_contacted: false,
          contact_id: "c-1",
          items: 1,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    await listCircleContacts();
    const inv = await inviteCircleContact({ channel: "telegram", alias: "Selam" });
    expect(inv.invite_token).toContain("tok-");

    const acc = await acceptCircleInvitation({ token: "tok-1234567890123456" });
    expect(acc.accepted).toBe(true);

    const alert = await sendCircleAlert({ share_location: false, lang: "en" });
    expect(alert.recipients).toBe(1);

    const proto = await runDangerProtocol({
      text: "synthetic threat",
      share_location: false,
      send_alert: false,
      lang: "en",
    });
    expect(proto.auto_contacted).toBe(false);

    await grantTakeover({
      contact_id: "c-1",
      items: [{ item_id: "i-1", wrapped_item_key: "wrapped" }],
    });
    await revokeTakeover({ contact_id: "c-1" });
    await revokeCircleContact("c-1");

    expect(requests.length).toBe(8);
    const alertReq = requests.find((r) => r.url.endsWith("/circle/alert"));
    expect(JSON.parse(alertReq!.body!).share_location).toBe(false);
  });
});
