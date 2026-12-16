"""Compare saved origin provenance against the later frozen first-release view."""

import csv
from datetime import datetime
import pyarrow.parquet as pq
from inventory import repo
from temporal import forecasts


def compare():
    rows = pq.read_table(
        repo / "datasets/green-aqi-v6-first-release/air_quality.parquet"
    ).to_pylist()
    frozen = {(r["timestamp"], r["grid_point_code"]): r for r in rows}
    with open("origin_differences.csv", "w") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            [
                "origin",
                "grid",
                "live_source",
                "F_source",
                "issued_persistence",
                "F_value",
            ]
        )
        for rec in forecasts():
            o = datetime.fromisoformat(rec["forecast_origin"])
            inputs = {
                x["grid_point_code"]: datetime.fromisoformat(x["aq_source_observed_at"])
                for x in rec["input_provenance"]
                if datetime.fromisoformat(x["slot"]) == o
            }
            for pred in rec["predictions"]:
                g = pred["grid_point_code"]
                if pred["horizon_hours"] != 1 or (o, g) not in frozen:
                    continue
                f = frozen[o, g]
                p = pred["persistence_prediction"]
                if p != f["pm2_5"] or inputs[g] != f["source_observed_at"]:
                    writer.writerow(
                        [o, g, inputs[g], f["source_observed_at"], p, f["pm2_5"]]
                    )


if __name__ == "__main__":
    compare()
