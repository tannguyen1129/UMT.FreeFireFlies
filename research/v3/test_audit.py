import unittest
import sys
from datetime import datetime
import json
import numpy as np
from inventory import repo, vm, official
from audit import metric, groups, bootstrap

sys.path.insert(0, str(repo / "research/ml"))
import evaluate_selector_v2_prospective as evaluator


class AuditTests(unittest.TestCase):
    def test_weights(self):
        y = np.array([0.0, 0.0, 1.0, np.nan])
        self.assertEqual(metric(y, np.ones(4), np.array([0.5, 0.5, 1, 1]))["mae"], 0.5)
        self.assertEqual(groups(np.array([[0, 0, 1], [0, 0, 1]]))[0], [[1, 2], [3]])

    def test_constant(self):
        self.assertEqual(bootstrap(np.zeros(48), 1)[24], [0, 0])

    def test_locked_replay(self):
        ref = official("prospective")
        models = repo / "experiments"
        lock = evaluator.verify_lock(
            repo / evaluator.DEFAULT_LOCK, repo, evaluator.PROTOCOL_SHA256
        )
        result = evaluator.evaluate(
            protocol_path=repo
            / "research/ml/protocols/safe-selector-v2-prospective.json",
            model_manifest_path=models / "safe-selector-v1/model-manifest.json",
            model_root=models,
            forecasts_dir=next(vm.glob("*forecasts/_data/origins-v2")),
            primary_dir=repo / "datasets/green-aqi-v6-first-release",
            secondary_dir=repo / "datasets/green-aqi-v6-future",
            now=datetime.fromisoformat(ref["evaluated_at"]),
            lock=lock,
        )
        for k, v in json.loads(json.dumps(result)).items():
            self.assertTrue(v == ref[k], k)


if __name__ == "__main__":
    unittest.main()
