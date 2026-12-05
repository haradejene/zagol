import { describe, expect, it } from "vitest";
import {
  asCaseStatus,
  asConsentPurposes,
  asEvidenceSource,
  asSeverity,
} from "@/lib/api/narrow";

describe("narrowing backend strings", () => {
  it("keeps known values", () => {
    expect(asSeverity("critical")).toBe("critical");
    expect(asCaseStatus("archived")).toBe("archived");
    expect(asEvidenceSource("telegram")).toBe("telegram");
  });

  it("never downgrades an unknown severity to none (prefer false alarms)", () => {
    expect(asSeverity("severe")).toBe("medium");
  });

  it("drops consent purposes the client cannot explain", () => {
    expect(asConsentPurposes(["deep_check", "something_new"])).toEqual(["deep_check"]);
  });
});
