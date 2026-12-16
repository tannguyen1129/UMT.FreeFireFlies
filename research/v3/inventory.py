import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[4]
repo = root / "src/UMT.FreeFireFlies"
vm = root / "vm2-runtime"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def official(name):
    return json.loads(
        (
            repo / f"experiments/safe-selector-v2-{name}-evaluation/evaluation.json"
        ).read_text()
    )


if __name__ == "__main__":
    files = {}
    checks = {}
    for folder in [
        vm,
        root / "research-data",
        *(
            repo / x
            for x in ("research", "experiments", "datasets", "config", "docs", "deploy")
        ),
    ]:
        for p in sorted(folder.rglob("*")):
            if p.is_file() and not p.is_symlink() and "__pycache__" not in p.parts:
                files[str(p.relative_to(root))] = [p.stat().st_size, digest(p)]

    def check(p, sha):
        key = str(p.relative_to(root))
        checks[key] = files.get(key, [None, None])[1] == sha

    for path in [
        *repo.glob("experiments/**/checksums.json"),
        *repo.glob("datasets/*/metadata.json"),
    ]:
        data = json.loads(path.read_text())
        for k, v in data.get(
            "checksums_sha256", data if path.name == "checksums.json" else {}
        ).items():
            check(path.parent / k, v)
    for k, v in official("prospective")["lock"]["files_sha256"].items():
        check(repo / k, v)
    for name in ["prospective", "holdout"]:
        check(
            repo / f"research/ml/evaluate_selector_v2_{name}.py",
            official(name)["evaluator_sha256"],
        )
    print(len(files), len(checks), [k for k, v in checks.items() if not v][:8])
    Path("ARTIFACT_MANIFEST.json").write_text(
        json.dumps(dict(files_bytes_sha256=files, checks=checks), indent=1)
    )
