# Paper 1 research deployment

This directory contains the deployment definition dedicated to the Paper 1
research data platform. It does not replace the OLP `docker-compose.yml` or
`docker-compose.fiware.yml` files in the repository root.

## Scope

The initial stack contains only:

- PostgreSQL with PostGIS
- MongoDB
- FIWARE Orion-LD
- the existing AQI service as the initial data collector

The collector reads its 25 query coordinates from the version-controlled
`config/research-grid.json` file. They are research grid points and must not be
represented as physical monitoring stations.

No host ports are published by this compose file.

## Network isolation

The deployment uses three explicitly named external Docker bridge networks:

| Network          | Purpose                                                             | Current members                          |
| ---------------- | ------------------------------------------------------------------- | ---------------------------------------- |
| `green-aqi-edge` | Reserved for a reviewed public ingress proxy                        | None                                     |
| `green-aqi-app`  | Collector-to-application communication and outbound upstream access | Collector, Orion-LD                      |
| `green-aqi-data` | Private database communication                                      | PostgreSQL, MongoDB, Orion-LD, collector |

`green-aqi-data` is created with `internal: true`. PostgreSQL and MongoDB
are connected only to this network. Orion-LD bridges the application and data
networks, while the collector uses the application network for upstream API
access and the data network for PostgreSQL access.

The edge network intentionally has no member in the initial stack because no
research endpoint is publicly exposed yet. A future ingress service may join
the edge and application networks after review.

Create the networks before the first deployment:

```bash
./deploy/scripts/create-networks.sh
```

## Configuration

Create the local environment file and replace all placeholders:

```bash
cp deploy/.env.example deploy/.env
chmod 600 deploy/.env
```

Never commit `deploy/.env` or real credentials.

Validate the rendered configuration without starting containers:

```bash
docker compose \
  --env-file deploy/.env \
  -f deploy/compose.research.yml \
  config
```

Do not start this stack until the research schema work in Phase 4 is complete.

Confirm that no port is published:

```bash
docker compose \
  --env-file deploy/.env \
  -f deploy/compose.research.yml \
  config | grep -nE 'published:|host_ip:'
```

The expected result is no output. After the stack is eventually deployed,
inspect each network with:

```bash
docker network inspect green-aqi-edge green-aqi-app green-aqi-data
```

## Persistent data

The stack declares two Docker named volumes:

- `research_postgres_data`
- `research_mongo5_data`

Removing these volumes can permanently destroy research data. Do not use
`docker compose down --volumes` for this deployment.

On a new PostgreSQL volume, scripts under `postgres/init/` create the research
schema. These bootstrap scripts do not rerun against a populated volume.
TypeORM schema synchronization is disabled for the research deployment.

## Collector runtime

The research collector runs air-quality and weather cycles independently. Both
default to a 15-minute interval and are constrained to 10-60 minutes. Requests
use a timeout, bounded concurrency, exponential retry backoff, and a delay
between batches. A failed grid point does not stop the remaining points.

PostgreSQL is written before Orion-LD synchronization. An Orion-LD outage is
logged but does not roll back or discard the primary observation. The legacy
OLP ingestion schedules are disabled in the research deployment.

Runtime tuning is available through the collector variables documented in
`.env.example`. Keep concurrency conservative to respect upstream rate limits.

## Health check

The collector exposes `GET /internal/health/research` on port 3002 inside the
application network only. The port is exposed to other containers but is not
published on the VM host.

The endpoint returns dependency status, collector state, latest source and
ingestion timestamps, records in the last hour and 24 hours, stale and missing
grid points, duplicate groups, and collection failure counts. Docker uses this
endpoint for the collector container healthcheck.

From the repository root, operators can print the JSON status with:

```bash
./deploy/scripts/healthcheck.sh
```

The `data.accumulation` section tracks common AQ/weather coverage toward the
M5.3 target (90 days by default), including remaining days and the estimated
readiness time. This is informational and does not mark a healthy collector as
degraded while the dataset is still accumulating. When readiness first changes
to true, the alert service sends a separate M5.3 completion email.

## Collector alerts

Set these values in `deploy/.env` to send deduplicated degraded and recovery
notifications. The webhook secret must never be committed:

```dotenv
RESEARCH_ALERT_ENABLED=true
RESEARCH_ALERT_WEBHOOK_URL=https://your-alert-receiver.example/webhook
RESEARCH_ALERT_WEBHOOK_FORMAT=generic
RESEARCH_ALERT_INTERVAL_SECONDS=60
RESEARCH_ALERT_REMINDER_MINUTES=60
```

`RESEARCH_ALERT_WEBHOOK_FORMAT` accepts `generic`, `slack`, or `discord`.
Alerts cover dependency failures, a disabled/stopping collector, collection
cycles that never succeeded, failed/stale/missing grid points, and duplicate
observation groups. A persistent incident produces at most one reminder per
configured reminder window; recovery generates a separate notification.

T2 traffic monitoring additionally reports the last TomTom HTTP status, cycle
duration, failed grid count, consecutive failed cycles, cumulative rate-limit
responses, stale observations, and duplicate slots. HTTP 429 is identified as a
quota/rate-limit incident in the email. The three provider-unsupported southern
grid points are explicitly excluded and therefore do not generate false alerts.

Email delivery uses authenticated SMTP. For Gmail, enable two-step verification
on the sender account and create a dedicated App Password; never place the normal
Google account password in this file:

```dotenv
RESEARCH_ALERT_EMAIL_TO=tandtnt15@gmail.com
RESEARCH_ALERT_EMAIL_FROM=Green-AQI Monitor <sender@gmail.com>
RESEARCH_ALERT_SMTP_HOST=smtp.gmail.com
RESEARCH_ALERT_SMTP_PORT=465
RESEARCH_ALERT_SMTP_SECURE=true
RESEARCH_ALERT_SMTP_USER=sender@gmail.com
RESEARCH_ALERT_SMTP_PASSWORD=your-16-character-app-password
```

Incident emails are written in Vietnamese and include a human-readable problem
description, impact signals, M5.2 accumulation progress, and diagnostic steps.

After changing the environment, rebuild and restart only the collector:

```bash
docker compose --env-file deploy/.env -f deploy/compose.research.yml up -d --build collector
```

Every notification contains the health-check and collector-log commands used
to start incident diagnosis. Test the receiver in a non-production channel by
temporarily stopping an internal dependency, then restore it and verify that
both `DEGRADED` and `RECOVERED` notifications arrive.

PostgreSQL backup, Google Drive initialization, restore testing, and the
nightly systemd schedule are documented in `BACKUP.md`.

Public exposure, Hetzner Cloud Firewall, and SSH/VPN validation are documented
in `SECURITY.md`.
