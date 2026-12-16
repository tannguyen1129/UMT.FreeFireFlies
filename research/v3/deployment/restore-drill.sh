#!/usr/bin/env bash
# VM2 historical drill. All writes target disposable, network-isolated containers only.
set -euo pipefail
dir=/opt/green-aqi/backups/postgres
pg=$dir/green_aqi_2026-12-16_020215.sql.gz
mg=$dir/green_aqi_mongo_2026-12-16_020215.archive.gz
sudo sha256sum -c "$pg.sha256" "$mg.sha256"
id=$(docker run --rm -d --network none --memory 512m --cpus .8 -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_USER=green_aqi postgis/postgis:15-3.5)
trap 'docker stop "$id" >/dev/null' EXIT
for i in $(seq 1 60); do docker exec "$id" pg_isready -h 127.0.0.1 -U green_aqi >/dev/null && break; sleep 1; done
docker exec "$id" createdb -U green_aqi -T template0 drill
sudo gzip -dc "$pg" | docker exec -i "$id" psql -Xq -v ON_ERROR_STOP=1 -U green_aqi -d drill >/dev/null
docker exec "$id" psql -XAt -U green_aqi -d drill -c "select (select count(*) from aq_grid_points),(select count(*) from air_quality_observations),(select count(*) from weather_observations)"
docker stop "$id" >/dev/null
trap - EXIT
id=$(docker run --rm -d --network none --memory 512m --cpus .8 mongo:5.0 --wiredTigerCacheSizeGB 0.25)
trap 'docker stop "$id" >/dev/null' EXIT
for i in $(seq 1 45); do docker exec "$id" mongo --quiet --eval 'db.runCommand({ping:1}).ok' >/dev/null && break; sleep 1; done
sudo cat "$mg" |docker exec -i "$id" mongorestore --gzip --archive 2>&1|tail -1
docker exec "$id" mongo --quiet --eval 'print(db.adminCommand({listDatabases:1}).databases.length)'
