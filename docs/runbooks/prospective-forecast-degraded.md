# Runbook: prospective forecast degraded

**Means:** An hourly origin exhausted its 45-minute retry window, or a
non-retryable integrity error prevented a valid forecast.

**First check:** inspect `/forecasts/health.json` and the container's structured
`prospective_forecast_retrying`, `prospective_forecast_written`, or
`prospective_forecast_failed` events. Check AQ collector health when the error
type is database/input related; check outbound DNS/Open-Meteo reachability when
it is network related.

**Response:** Do not edit or replace an existing origin artifact. Restore the
dependency for later origins and record the affected origin as degraded or
missing in the final completeness report. Escalate any checksum mismatch or
two consecutive degraded/missing origins to the research owner.
