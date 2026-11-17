import {
  assertOutsideAqBackfillFreeze,
  buildDailyWindows,
  parseBackfillArgs,
} from "./backfill-air-quality";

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

  describe("v2 prospective air-quality backfill freeze", () => {
    const during = new Date("2026-11-20T00:00:00Z");
    const d = (value: string) => new Date(value);

    it("rejects air-quality ranges that overlap the window while it is open", () => {
      for (const source of ["air-quality", "all"] as const) {
        expect(() =>
          assertOutsideAqBackfillFreeze(
            source,
            d("2026-11-15T00:00:00Z"),
            d("2026-11-16T01:00:00Z"),
            during,
          ),
        ).toThrow("Air-quality backfill is frozen");
        expect(() =>
          assertOutsideAqBackfillFreeze(
            source,
            d("2026-12-14T00:00:00Z"),
            d("2026-12-20T00:00:00Z"),
            during,
          ),
        ).toThrow("Air-quality backfill is frozen");
      }
    });

    it("allows ranges ending at the freeze start and weather-only sources", () => {
      expect(() =>
        assertOutsideAqBackfillFreeze(
          "air-quality",
          d("2026-11-10T00:00:00Z"),
          d("2026-11-16T00:00:00Z"),
          during,
        ),
      ).not.toThrow();
      expect(() =>
        assertOutsideAqBackfillFreeze(
          "open-meteo-weather",
          d("2026-11-16T00:00:00Z"),
          d("2026-11-20T00:00:00Z"),
          during,
        ),
      ).not.toThrow();
    });

    it("lifts the freeze once the window has ended", () => {
      expect(() =>
        assertOutsideAqBackfillFreeze(
          "air-quality",
          d("2026-11-16T00:00:00Z"),
          d("2026-12-15T00:00:00Z"),
          d("2026-12-15T00:00:00Z"),
        ),
      ).not.toThrow();
    });
  });
});
