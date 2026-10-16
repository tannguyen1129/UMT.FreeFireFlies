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

## Email watchdog

The collector independently reads `/forecasts/health.json` from the shared
read-only volume and uses the existing `RESEARCH_ALERT_EMAIL_*` SMTP settings.
It sends Vietnamese email for retrying state lasting at least five checks,
degraded/error state, a missing health file after the ten-minute startup grace,
or health older than three minutes. Changed severity sends immediately,
unchanged incidents repeat at `RESEARCH_ALERT_REMINDER_MINUTES`, and recovery
sends once when health returns to normal.
