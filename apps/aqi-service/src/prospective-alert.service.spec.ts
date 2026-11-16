import {
  buildProspectiveEmail,
  classifyProspectiveHealth,
  parseProspectiveAlertState,
  shouldNotifyProspectiveIssue,
} from "./prospective-alert.service";

describe("prospective forecast alert policy", () => {
  const now = new Date("2026-10-17T01:10:00Z").getTime();

  it("alerts on sustained retry, degraded, error and stale health", () => {
    expect(
      classifyProspectiveHealth(
        { status: "retrying", checked_at: "2026-10-17T01:09:30Z", attempts: 4 },
        now,
      ),
    ).toBeNull();
    expect(
      classifyProspectiveHealth(
        { status: "retrying", checked_at: "2026-10-17T01:09:30Z", attempts: 5 },
        now,
      ),
    ).toBe("retrying");
    expect(
      classifyProspectiveHealth(
        { status: "degraded", checked_at: "2026-10-17T01:09:30Z" },
        now,
      ),
    ).toBe("degraded");
    expect(
      classifyProspectiveHealth(
        { status: "ok", checked_at: "2026-10-17T01:00:00Z" },
        now,
      ),
    ).toBe("stale");
  });

  it("allows startup grace and healthy waiting before the future window", () => {
    expect(
      classifyProspectiveHealth(
        null,
        new Date("2026-10-16T23:00:00Z").getTime(),
      ),
    ).toBeNull();
    expect(
      classifyProspectiveHealth(
        null,
        new Date("2026-10-17T00:09:59Z").getTime(),
      ),
    ).toBeNull();
    expect(
      classifyProspectiveHealth(
        null,
        new Date("2026-10-17T00:10:00Z").getTime(),
      ),
    ).toBe("missing");
  });

  it("treats waiting after the future window as finished, not an incident", () => {
    expect(
      classifyProspectiveHealth(
        { status: "waiting", checked_at: "2026-11-16T01:00:00Z" },
        new Date("2026-11-16T01:00:30Z").getTime(),
      ),
    ).toBeNull();
    expect(
      classifyProspectiveHealth(
        { status: "waiting", checked_at: "2026-11-15T23:59:30Z" },
        new Date("2026-11-15T23:59:50Z").getTime(),
      ),
    ).toBe("waiting_after_start");
  });

  it("builds Vietnamese incident and recovery email content", () => {
    const incident = buildProspectiveEmail("degraded", false, {
      status: "degraded",
      checked_at: "2026-10-17T01:09:30Z",
      latest_origin: "2026-10-17T01:00:00Z",
    });
    expect(incident.subject).toContain("[DỰ BÁO DEGRADED]");
    expect(incident.text).toContain("2026-10-17T01:00:00Z");
    const recovery = buildProspectiveEmail(null, true, { status: "ok" });
    expect(recovery.subject).toContain("[ĐÃ PHỤC HỒI]");
  });

  it("notifies immediately when severity changes and deduplicates repeats", () => {
    expect(
      shouldNotifyProspectiveIssue("degraded", "retrying", 100, 101, 60),
    ).toBe(true);
    expect(
      shouldNotifyProspectiveIssue("degraded", "degraded", 100, 101, 60),
    ).toBe(false);
    expect(
      shouldNotifyProspectiveIssue("degraded", "degraded", 100, 160, 60),
    ).toBe(true);
  });

  it("validates persisted alert state before restoring it", () => {
    expect(
      parseProspectiveAlertState(
        JSON.stringify({ active_issue: "degraded", last_alert_at: 123 }),
      ),
    ).toEqual({ active_issue: "degraded", last_alert_at: 123 });
    expect(() =>
      parseProspectiveAlertState(
        JSON.stringify({ active_issue: "unknown", last_alert_at: 123 }),
      ),
    ).toThrow("invalid prospective alert state");
    expect(() => parseProspectiveAlertState("{broken")).toThrow();
  });
});
