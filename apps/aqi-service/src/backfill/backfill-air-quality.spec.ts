import { buildDailyWindows, parseBackfillArgs } from "./backfill-air-quality";

describe("backfill-air-quality command", () => {
  it("parses an end-exclusive UTC date range", () => {
    const options = parseBackfillArgs([
      "--start-date",
      "2026-08-01",
      "--end-date",
      "2026-08-03",
      "--grid-version",
      "hcmc-grid-v1",
      "--batch-size",
      "4",
      "--dry-run",
    ]);
    expect(options.startDate.toISOString()).toBe("2026-08-01T00:00:00.000Z");
    expect(options.endDate.toISOString()).toBe("2026-08-03T00:00:00.000Z");
    expect(options.source).toBe("air-quality");
    expect(options.batchSize).toBe(4);
    expect(options.dryRun).toBe(true);
  });

  it("builds daily windows and preserves a partial final day", () => {
    const windows = buildDailyWindows(
      new Date("2026-08-01T06:00:00Z"),
      new Date("2026-08-03T02:00:00Z"),
    );
    expect(windows).toHaveLength(2);
    expect(windows[0].end.toISOString()).toBe("2026-08-02T06:00:00.000Z");
    expect(windows[1].end.toISOString()).toBe("2026-08-03T02:00:00.000Z");
  });

  it("rejects invalid ranges and unsupported sources", () => {
    expect(() =>
      parseBackfillArgs([
        "--start-date",
        "2026-08-03",
        "--end-date",
        "2026-08-01",
        "--grid-version",
        "hcmc-grid-v1",
      ]),
    ).toThrow("--end-date must be after --start-date");
    expect(() =>
      parseBackfillArgs([
        "--start-date",
        "2026-08-01",
        "--end-date",
        "2026-08-03",
        "--grid-version",
        "hcmc-grid-v1",
        "--source",
        "unknown",
      ]),
    ).toThrow(
      "--source must be air-quality, weather, open-meteo-weather, or all",
    );
  });
});
