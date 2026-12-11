"""Tests for the scheduled alignment checker (tools/alignment_check.py).

Pure stdlib, deterministic, no network, no wall clock. Run under pytest or
directly with: python tests/test_alignment_check.py
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parents[1] / "tools"
_SPEC = importlib.util.spec_from_file_location(
    "alignment_check", _TOOLS / "alignment_check.py"
)
alignment_check = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(alignment_check)


def write_state(root, reconcile):
    state = root / "state"
    state.mkdir(parents=True, exist_ok=True)
    (state / "reconcile.json").write_text(
        json.dumps(reconcile), encoding="utf-8"
    )
    return root


def reconcile_fixture(
    hf_rows=None,
    gh_rows=None,
    orphaned_hf=None,
    orphaned_repo_claims=None,
):
    hf_rows = hf_rows if hf_rows is not None else [{"state": "LINKED"}]
    gh_rows = gh_rows if gh_rows is not None else [{"state": "NOT_A_PUBLISHER"}]
    if orphaned_hf is None:
        orphaned_hf = [r for r in hf_rows if r["state"] != "LINKED"]
    if orphaned_repo_claims is None:
        orphaned_repo_claims = [r for r in gh_rows if r.get("missing_targets")]
    return {
        "hf_to_source": hf_rows,
        "source_to_hf": gh_rows,
        "orphaned_hf": orphaned_hf,
        "orphaned_repo_claims": orphaned_repo_claims,
        "version_drift": [],
        "naming_inconsistencies": [],
        "schema_version_skew": [],
    }


BASELINE = {
    "metrics": {
        "orphaned_hf": 21,
        "orphaned_repo_claims": 13,
        "claimed_target_missing": 5,
        "version_drift": 2,
        "naming_inconsistencies": 0,
        "schema_version_skew": 7,
        "hf_artifacts": 107,
        "github_repos": 118,
    }
}


def _write_baseline(tmp_path):
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(BASELINE), encoding="utf-8")
    return str(path)


def test_pass_when_at_baseline(tmp_path):
    rows_hf = [{"state": "LINKED"} for _ in range(107)]
    rows_gh = [{"state": "HAS_TARGET"} for _ in range(118)]
    root = write_state(tmp_path, reconcile_fixture(rows_hf, rows_gh))
    out = tmp_path / "verdict.json"
    rc = alignment_check.main([
        "--state", str(root), "--baseline",
        _write_baseline(tmp_path), "--out", str(out),
    ])
    assert rc == 0
    verdict = json.loads(out.read_text(encoding="utf-8"))
    assert verdict["verdict"] == "PASS"
    assert verdict["checked"] == 8
    assert verdict["regressions"] == []


def test_fail_when_gap_grows(tmp_path):
    rows_hf = [{"state": "LINKED"} for _ in range(107)]
    rows_hf.append({"state": "NO_SOURCE_LINK"})
    root = write_state(tmp_path, reconcile_fixture(rows_hf))
    rc = alignment_check.main([
        "--state", str(root), "--baseline", _write_baseline(tmp_path),
    ])
    assert rc == 1


def test_fail_when_inventory_shrinks(tmp_path):
    rows_hf = [{"state": "LINKED"} for _ in range(106)]
    root = write_state(tmp_path, reconcile_fixture(rows_hf))
    rc = alignment_check.main([
        "--state", str(root), "--baseline", _write_baseline(tmp_path),
    ])
    assert rc == 1


def test_abstain_when_state_missing(tmp_path):
    rc = alignment_check.main([
        "--state", str(tmp_path), "--baseline", _write_baseline(tmp_path),
    ])
    assert rc == 2


def test_abstain_when_baseline_malformed(tmp_path):
    root = write_state(tmp_path, reconcile_fixture())
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    rc = alignment_check.main([
        "--state", str(root), "--baseline", str(path),
    ])
    assert rc == 2


def test_abstain_on_malformed_rows(tmp_path):
    root = write_state(tmp_path, {"hf_to_source": "nope"})
    rc = alignment_check.main([
        "--state", str(root), "--baseline", _write_baseline(tmp_path),
    ])
    assert rc == 2


def test_improvements_recorded_but_pass(tmp_path):
    rows_hf = [{"state": "LINKED"} for _ in range(107)]
    rows_gh = [{"state": "HAS_TARGET"} for _ in range(118)]
    root = write_state(
        tmp_path, reconcile_fixture(rows_hf, rows_gh, orphaned_hf=[])
    )
    rc = alignment_check.main([
        "--state", str(root), "--baseline", _write_baseline(tmp_path),
    ])
    assert rc == 0


def test_update_baseline_re_pins(tmp_path):
    rows_hf = [{"state": "LINKED"} for _ in range(90)]
    rows_gh = [{"state": "NOT_A_PUBLISHER"} for _ in range(80)]
    root = write_state(tmp_path, reconcile_fixture(rows_hf, rows_gh))
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps(BASELINE), encoding="utf-8")
    rc = alignment_check.main([
        "--state", str(root), "--baseline", str(baseline),
        "--update-baseline",
    ])
    assert rc == 0
    pinned = json.loads(baseline.read_text(encoding="utf-8"))
    assert pinned["metrics"]["hf_artifacts"] == 90
    assert pinned["metrics"]["github_repos"] == 80


def test_current_metrics_rejects_negative(tmp_path):
    root = write_state(
        tmp_path,
        {"hf_to_source": [], "source_to_hf": [], "orphaned_hf": [-1]},
    )
    assert alignment_check.current_metrics(
        json.loads((root / "state" / "reconcile.json").read_text(encoding="utf-8"))
    ) is None


def main():
    tests = [
        (name, value)
        for name, value in sorted(globals().items())
        if name.startswith("test_") and callable(value)
    ]
    import tempfile

    failures = 0
    for name, test in tests:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                test(Path(tmp))
            except Exception as exc:
                failures += 1
                print("BAD " + name + ": " + type(exc).__name__ + ": " + str(exc))
            else:
                print("OK " + name)
    print("SUMMARY: " + str(len(tests) - failures) + " passed, " + str(failures) + " failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
