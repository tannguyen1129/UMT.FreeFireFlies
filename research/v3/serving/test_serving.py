"""Phase 5 verification on synthetic fixtures only. No prospective data."""

import gzip
import json
import math
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import evaluator as ev  # noqa: E402
import forecaster as fc  # noqa: E402

from pipeline.events import AQ, WEATHER, append, connect, sha, stamp  # noqa: E402
from pipeline.features import HOUR  # noqa: E402

UTC = timezone.utc
O = datetime(2026, 12, 20, 5, tzinfo=UTC)
GRID = json.loads((HERE / "research-grid.json").read_text())
POINTS = sorted(p["id"] for p in GRID["points"])
RESULTS = HERE.parent / "adaptive/results"
MODEL = fc.Model(RESULTS)


def weather(speed=2.5, direction=120.0):
    return {
        "temperature": 28.0,
        "humidity": 70.0,
        "pressure": 1009.0,
        "wind_speed": speed,
        "wind_direction": direction,
        "clouds": 40.0,
        "rain": 0.0,
    }


def fill(db, origin=O, skip_future=(), skip_aq=()):
    for j, g in enumerate(POINTS):
        for h in range(-23, 4):
            slot = origin + h * HOUR
            anchor = min(slot, origin)
            if h <= 0 and g not in skip_aq:
                append(
                    db,
                    grid_id=g,
                    source="openweathermap",
                    data_vintage="F",
                    source_valid_at=slot - timedelta(minutes=2),
                    fetched_at=slot - timedelta(minutes=1),
                    ingested_at=slot - timedelta(minutes=1),
                    raw_payload_hash=sha(b"aq"),
                    units=AQ,
                    measurements={"pm2_5": 5.0 + j + 0.5 * (h % 5)},
                )
            if h > 0 and g in skip_future:
                continue
            append(
                db,
                grid_id=g,
                source="open-meteo",
                data_vintage="weather_forecast",
                source_valid_at=slot,
                source_issued_at=anchor - 6 * HOUR,
                fetched_at=anchor - 5 * HOUR,
                ingested_at=anchor - 5 * HOUR,
                raw_payload_hash=sha(b"icon"),
                units=WEATHER,
                measurements=weather(speed=1.0 + 0.1 * j),
            )
    db.commit()


class Forecaster(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.shadow_path = self.dir / "shadow.sqlite"
        db = connect(self.shadow_path)
        fill(db)
        db.close()
        self.shadow = fc.open_shadow(self.shadow_path)
        self.store = fc.open_store(self.dir / "forecasts.sqlite")
        self.addCleanup(self.shadow.close)
        self.addCleanup(self.store.close)

    def run_at(self, minutes, store=None, model=MODEL, origin=O):
        now = origin + timedelta(minutes=minutes)
        return fc.issue(self.shadow, store or self.store, GRID, model, origin, now, clock=lambda: now)

    def test_golden_equals_reference(self):
        body = json.loads(gzip.decompress((HERE / "golden.json.gz").read_bytes()))
        for case in body["cases"]:
            _, _, v3, alpha, _ = MODEL.forecast(case["record"])
            np.testing.assert_array_equal(v3, np.array(case["v3"]))
            np.testing.assert_array_equal(alpha, np.array(case["alpha"]))
        bad = body["cases"][1]
        self.assertTrue(all(bad["alpha"][j][h] == 0 for j in (3, 7) for h in (1, 2)))

    def test_reference_bundle_when_available(self):
        try:
            sys.path.insert(0, str(HERE.parent / "adaptive"))
            from bundle import Candidate
        except Exception as error:  # VM2 container has no Phase 4 environment
            self.skipTest(f"reference bundle unavailable: {error}")
        ref = Candidate(RESULTS)
        record = fc.build(self.shadow, GRID, O, **fc.SOURCES)
        v_ref, a_ref = ref.forecast(record)
        _, _, v3, alpha, good = MODEL.forecast(record)
        np.testing.assert_array_equal(v3, v_ref)
        np.testing.assert_array_equal(alpha, a_ref)
        self.assertTrue(good.all())

    def test_issue_rows_and_keys(self):
        out = self.run_at(7)
        self.assertEqual(out["result"], "issued")
        self.assertEqual(out["status"], "ok")
        rows = self.store.execute("SELECT model, h, count(*) FROM forecasts GROUP BY 1, 2").fetchall()
        counts = {(m, h): n for m, h, n in rows}
        self.assertEqual(counts[("Persistence", 1)], 25)
        self.assertEqual(counts[(fc.OFFICIAL, 3)], 25)
        self.assertEqual(counts[("M3-raw", 2)], 25)
        self.assertNotIn(("M3-raw", 1), counts)
        h1 = self.store.execute(
            "SELECT a.value = b.value FROM forecasts a JOIN forecasts b USING(origin, grid_id, h)"
            " WHERE a.model=? AND b.model='Persistence' AND h=1",
            (fc.OFFICIAL,),
        ).fetchall()
        self.assertTrue(all(r[0] for r in h1))
        alphas = {r[0] for r in self.store.execute("SELECT alpha FROM forecasts WHERE model=? AND h=3", (fc.OFFICIAL,))}
        self.assertEqual(alphas, {0.15})

    def test_restart_is_idempotent_and_point_in_time(self):
        first = self.run_at(7)
        db = connect(self.shadow_path)  # data arriving after the cutoff
        append(
            db,
            grid_id=POINTS[0],
            source="openweathermap",
            data_vintage="F",
            source_valid_at=O,
            fetched_at=O + timedelta(minutes=2),
            ingested_at=O + timedelta(minutes=2),
            raw_payload_hash=sha(b"late"),
            units=AQ,
            measurements={"pm2_5": 99.0},
        )
        append(
            db,
            grid_id=POINTS[0],
            source="open-meteo",
            data_vintage="weather_forecast",
            source_valid_at=O,
            source_issued_at=O - timedelta(minutes=5),
            fetched_at=O + timedelta(minutes=3),
            ingested_at=O + timedelta(minutes=3),
            raw_payload_hash=sha(b"newrun"),
            units=WEATHER,
            measurements=weather(speed=9.0, direction=10.0),
        )
        db.commit()
        db.close()
        again = self.run_at(9)
        later = self.run_at(600)
        self.assertEqual(first["result"], "issued")
        self.assertEqual(again["result"], "verified_identical")
        self.assertEqual(later["result"], "verified_identical")

    def test_conflicting_reissue_fails(self):
        self.run_at(7)
        changed = fc.Model(RESULTS)
        changed.cfg = dict(changed.cfg, default=[0.0, 0.5, 0.5])
        with self.assertRaises(fc.Conflict):
            self.run_at(8, model=changed)

    def test_late_first_issue_refused(self):
        self.assertEqual(self.run_at(16)["result"], "late_refused")
        now = O + timedelta(minutes=14)
        out = fc.issue(self.shadow, self.store, GRID, MODEL, O, now, clock=lambda: O + timedelta(minutes=16))
        self.assertEqual(out["result"], "late_refused")
        self.assertEqual(self.store.execute("SELECT count(*) FROM issues").fetchone()[0], 0)
        with self.assertRaises(ValueError):
            fc.issue(self.shadow, self.store, GRID, MODEL, O + HOUR, O)

    def test_store_is_append_only(self):
        self.run_at(7)
        for sql in (
            "UPDATE forecasts SET value=0",
            "DELETE FROM forecasts",
            "UPDATE issues SET status='x'",
            "DELETE FROM issues",
        ):
            with self.assertRaises(sqlite3.DatabaseError):
                self.store.execute(sql)
        foreign = self.dir / "foreign.sqlite"
        sqlite3.connect(foreign).execute("CREATE TABLE t(x)").connection.commit()
        with self.assertRaises(ValueError):
            fc.open_store(foreign)

    def test_missing_inputs_fall_back_to_persistence(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "shadow.sqlite"
        db = connect(path)
        fill(db, skip_future={POINTS[2]}, skip_aq={POINTS[5]})
        db.close()
        shadow = fc.open_shadow(path)
        self.addCleanup(shadow.close)
        store = fc.open_store(Path(tmp.name) / "f.sqlite")
        self.addCleanup(store.close)
        now = O + timedelta(minutes=7)
        out = fc.issue(shadow, store, GRID, MODEL, O, now, clock=lambda: now)
        self.assertEqual(out["status"], "fallback")
        paths = {r[0] for r in store.execute("SELECT path FROM forecasts WHERE model=?", (fc.OFFICIAL,))}
        self.assertEqual(paths, {"fallback:missing_inputs"})
        points = {r[0] for r in store.execute("SELECT DISTINCT grid_id FROM forecasts")}
        self.assertEqual(points, set(POINTS) - {POINTS[5]})
        self.assertEqual(store.execute("SELECT count(*) FROM forecasts WHERE model='M3-raw'").fetchone()[0], 0)
        self.assertEqual(fc.issue(shadow, store, GRID, MODEL, O, now)["result"], "verified_identical")


def synthetic(path, origins, v3=None, late=(), skip=(), h1_shift=0.0, artifact="a" * 64, paths="model"):
    db = fc.open_store(path)
    for i, o in enumerate(origins):
        if i in skip:
            continue
        key = stamp(o)
        issued = o + timedelta(minutes=16 if i in late else 6)
        db.execute("INSERT INTO issues VALUES(?,?,?,?,?,?)", (key, stamp(issued), "ok", "", "r" * 64, artifact))
        for g in POINTS:
            for h in (1, 2, 3):
                p = TARGET(o, g)
                db.execute("INSERT INTO forecasts VALUES(?,?,?,?,?,?,?)", (key, g, h, "Persistence", p, None, "persistence"))
                value = p + h1_shift if h == 1 else v3(o, g, h)
                path_h = "persistence" if h == 1 else paths
                db.execute("INSERT INTO forecasts VALUES(?,?,?,?,?,?,?)", (key, g, h, fc.OFFICIAL, value, 0.2, path_h))
    db.commit()
    db.close()


def TARGET(slot, g):
    return 10.0 + POINTS.index(g) + (slot.hour % 4)


def targets(first, end, value=TARGET):
    rows, t = [], first
    while t < end + 3 * HOUR:
        rows += [[stamp(t), g, value(t, g), "e"] for g in POINTS]
        t += HOUR
    return {"first_origin": stamp(first), "end_exclusive": stamp(end), "grid_hash": sha(json.dumps(GRID, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()), "targets": rows}


class Evaluator(unittest.TestCase):
    N = 48

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.first = O
        self.end = O + self.N * HOUR
        self.origins = [O + i * HOUR for i in range(self.N)]

    def run_eval(self, value=TARGET, **kw):
        path = self.dir / f"s{len(list(self.dir.iterdir()))}.sqlite"
        kw.setdefault("v3", lambda o, g, h: value(o + h * HOUR, g) + 1.0)
        artifact = kw.pop("expected", "a" * 64)
        synthetic(path, self.origins, **kw)
        return ev.evaluate(path, targets(self.first, self.end, value), GRID, artifact, self.first, self.end)

    def test_known_answer(self):
        r = self.run_eval()
        # Persistence error = |T(o) - T(o+h)|; V3 error = 1 everywhere.
        errs = [abs(TARGET(o, g) - TARGET(o + h * HOUR, g)) for o in self.origins for g in POINTS for h in (2, 3)]
        self.assertAlmostEqual(r["primary"]["mae_v3"], 1.0, places=12)
        self.assertAlmostEqual(r["primary"]["mae_persistence"], sum(errs) / len(errs), places=12)
        self.assertEqual(r["passed"]["G4"], "NOT_EVALUABLE")
        self.assertEqual(r["overall"], "SUPPORTED_WITHIN_OBSERVED_RANGE")
        self.assertTrue(r["overall_supported"])
        self.assertFalse(r["high_pollution_validated"])
        self.assertIn("pooled", r["gates"]["G2"])
        self.assertEqual(r["issuance"]["minutes_after_origin_max"], 6.0)
        self.assertEqual(r["issuance"]["min_effective_lead_1h_minutes"], 54.0)
        self.assertEqual(r["gates"]["G7"]["coverage"], 1.0)
        self.assertTrue(all(r["passed"][g] is True for g in ("G1", "G2", "G3", "G5", "G6", "G7")))

    def test_missing_and_late_scored_as_persistence(self):
        r = self.run_eval(skip={0, 1, 2}, late={3})
        self.assertEqual(r["missing_origins"], 4)
        self.assertEqual(r["gates"]["G6"]["late_issues"], 1)
        self.assertFalse(r["passed"]["G6"])
        keep = [o for i, o in enumerate(self.origins) if i > 3]
        v = [1.0 for o in keep for g in POINTS for h in (2, 3)]
        p_all = [abs(TARGET(o, g) - TARGET(o + h * HOUR, g)) for o in self.origins for g in POINTS for h in (2, 3)]
        itt = v + [abs(TARGET(o, g) - TARGET(o + h * HOUR, g)) for o in self.origins[:4] for g in POINTS for h in (2, 3)]
        self.assertAlmostEqual(r["primary"]["mae_v3"], sum(itt) / len(itt), places=12)
        self.assertAlmostEqual(r["primary"]["mae_persistence"], sum(p_all) / len(p_all), places=12)

    def test_invalidation(self):
        r = self.run_eval(skip=set(range(6)))
        self.assertEqual(r["invalidation_limit"], 5)
        self.assertEqual(r["overall"], "INVALIDATED")
        self.assertFalse(r["overall_supported"])

    def test_elevated_gate(self):
        high = lambda t, g: 40.0 + POINTS.index(g) + (t.hour % 4)  # noqa: E731
        worse = lambda o, g, h: high(o + h * HOUR, g) + 9.0  # noqa: E731
        r = self.run_eval(value=high, v3=worse)
        self.assertGreaterEqual(r["gates"]["G4"]["pairs"], 100)
        self.assertEqual(r["passed"]["G4"], "FAIL")
        self.assertEqual(r["gates"]["G4"]["episodes"], 1)
        self.assertEqual(r["overall"], "NOT_ESTABLISHED")
        self.assertFalse(r["high_pollution_validated"])

    def test_h1_policy_artifact_and_gap(self):
        self.assertFalse(self.run_eval(h1_shift=0.5)["passed"]["G5"])
        self.assertFalse(self.run_eval(expected="b" * 64)["passed"]["G6"])
        gap = self.run_eval(skip=set(range(10, 35)))
        self.assertEqual(gap["gates"]["G7"]["longest_gap_h"], 25)
        self.assertFalse(gap["passed"]["G7"])
        self.assertFalse(self.run_eval(paths="fallback:invalid_channel")["passed"]["G7"])

    def test_deadline_and_episodes(self):
        self.assertEqual(ev.DEADLINE, fc.DEADLINE)
        self.assertEqual(ev.DEADLINE, timedelta(minutes=15))
        self.assertEqual(ev.episodes([0, 1, 2, 5, 10, 11, 30]), 3)
        self.assertEqual(ev.episodes([]), 0)

    def test_wrong_target_window_rejected(self):
        path = self.dir / "w.sqlite"
        synthetic(path, self.origins, v3=lambda o, g, h: 1.0)
        with self.assertRaises(ValueError):
            ev.evaluate(path, targets(self.first, self.end + HOUR), GRID, "a" * 64, self.first, self.end)

    def test_independent_recomputation(self):
        rng = np.random.default_rng(7)
        noise = {(i, g, h): float(rng.normal(0, 2)) for i in range(self.N) for g in POINTS for h in (2, 3)}
        v3 = lambda o, g, h: TARGET(o + h * HOUR, g) + noise[(self.origins.index(o), g, h)]  # noqa: E731
        r = self.run_eval(v3=v3)
        # Pure-Python recomputation of the primary statistic and its bootstrap interval.
        d = []
        num_v = num_p = 0.0
        for i, o in enumerate(self.origins):
            row = []
            for g in POINTS:
                for h in (2, 3):
                    y = TARGET(o + h * HOUR, g)
                    a, b = abs(v3(o, g, h) - y), abs(TARGET(o, g) - y)
                    num_v += a
                    num_p += b
                    row.append(a - b)
            d.append(math.fsum(row) / len(row))
        n_keys = self.N * len(POINTS) * 2
        self.assertAlmostEqual(r["primary"]["mae_v3"], num_v / n_keys, places=10)
        self.assertAlmostEqual(r["primary"]["mae_persistence"], num_p / n_keys, places=10)
        gen = np.random.default_rng(ev.SEED)
        starts = gen.integers(self.N, size=(ev.DRAWS, (self.N + 23) // 24)).tolist()
        means = []
        for s in starts:
            idx = [(b + j) % self.N for b in s for j in range(24)][: self.N]
            means.append(math.fsum(d[k] for k in idx) / self.N)
        means.sort()

        def pct(q):
            x = q / 100 * (len(means) - 1)
            lo = math.floor(x)
            return means[lo] + (means[min(lo + 1, len(means) - 1)] - means[lo]) * (x - lo)

        lo, hi = r["primary"]["delta_ci95"]
        self.assertAlmostEqual(lo, pct(2.5), places=10)
        self.assertAlmostEqual(hi, pct(97.5), places=10)


if __name__ == "__main__":
    unittest.main()
