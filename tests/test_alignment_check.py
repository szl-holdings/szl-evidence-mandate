"""Tests for the scheduled alignment checker (tools/alignment_check.py).

Pure stdlib, deterministic, no network, no wall clock. Run under pytest or
directly with: python tests/test_alignment_check.py
"""

from __future__ import annotations

import contextlib
import hashlib
import io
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
    must((rc == 0), 'legacy regression assertion (original test)')
    verdict = json.loads(out.read_text(encoding="utf-8"))
    must((verdict["verdict"] == "PASS"), 'legacy regression assertion (original test)')
    must((verdict["checked"] == 8), 'legacy regression assertion (original test)')
    must((verdict["regressions"] == []), 'legacy regression assertion (original test)')


def test_fail_when_gap_grows(tmp_path):
    rows_hf = [{"state": "LINKED"} for _ in range(107)]
    rows_hf.append({"state": "NO_SOURCE_LINK"})
    root = write_state(tmp_path, reconcile_fixture(rows_hf))
    rc = alignment_check.main([
        "--state", str(root), "--baseline", _write_baseline(tmp_path),
    ])
    must((rc == 1), 'legacy regression assertion (original test)')


def test_fail_when_inventory_shrinks(tmp_path):
    rows_hf = [{"state": "LINKED"} for _ in range(106)]
    root = write_state(tmp_path, reconcile_fixture(rows_hf))
    rc = alignment_check.main([
        "--state", str(root), "--baseline", _write_baseline(tmp_path),
    ])
    must((rc == 1), 'legacy regression assertion (original test)')


def test_abstain_when_state_missing(tmp_path):
    rc = alignment_check.main([
        "--state", str(tmp_path), "--baseline", _write_baseline(tmp_path),
    ])
    must((rc == 2), 'legacy regression assertion (original test)')


def test_abstain_when_baseline_malformed(tmp_path):
    root = write_state(tmp_path, reconcile_fixture())
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    rc = alignment_check.main([
        "--state", str(root), "--baseline", str(path),
    ])
    must((rc == 2), 'legacy regression assertion (original test)')


def test_abstain_on_malformed_rows(tmp_path):
    root = write_state(tmp_path, {"hf_to_source": "nope"})
    rc = alignment_check.main([
        "--state", str(root), "--baseline", _write_baseline(tmp_path),
    ])
    must((rc == 2), 'legacy regression assertion (original test)')


def test_improvements_recorded_but_pass(tmp_path):
    rows_hf = [{"state": "LINKED"} for _ in range(107)]
    rows_gh = [{"state": "HAS_TARGET"} for _ in range(118)]
    root = write_state(
        tmp_path, reconcile_fixture(rows_hf, rows_gh, orphaned_hf=[])
    )
    rc = alignment_check.main([
        "--state", str(root), "--baseline", _write_baseline(tmp_path),
    ])
    must((rc == 0), 'legacy regression assertion (original test)')


def must(condition, label):
    # New safety regressions stay effective even under python -O.
    if not condition:
        raise AssertionError(label)


def proposal(root, baseline, *extra):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = alignment_check.main([
            "--state", str(root), "--baseline", str(baseline),
            "--update-baseline", *extra,
        ])
    return rc, json.loads(out.getvalue()), out.getvalue()


def test_update_baseline_is_review_only_even_when_inventory_shrinks(tmp_path):
    rows_hf = [{"state": "LINKED"} for _ in range(90)]
    rows_gh = [{"state": "NOT_A_PUBLISHER"} for _ in range(80)]
    root = write_state(tmp_path, reconcile_fixture(rows_hf, rows_gh))
    baseline = Path(_write_baseline(tmp_path))
    before = baseline.read_bytes()
    report_file = tmp_path / "proposal.json"
    rc, held, stdout = proposal(root, baseline, "--out", str(report_file))
    must(rc == 2 and held["verdict"] == "HOLD", "nonpassing proposal")
    must(held["release_admission"] == "HOLD", "durable hold")
    must(held["observation_authority"] == "UNVERIFIED", "unverified observation")
    must(held["comparison"]["regression_status"] == "REGRESSIONS_FOUND", "shrink regression")
    must(held["before"] == BASELINE["metrics"], "before")
    must(held["after"]["hf_artifacts"] == 90 and held["after"]["github_repos"] == 80, "after")
    must(baseline.read_bytes() == before, "baseline immutable")
    must(held["provenance"]["baseline_sha256"] == hashlib.sha256(before).hexdigest(), "baseline hash")
    state = root / "state" / "reconcile.json"
    must(held["provenance"]["reconcile_sha256"] == hashlib.sha256(state.read_bytes()).hexdigest(), "input hash")
    must(report_file.read_text(encoding="utf-8") == stdout, "same durable report")
    must(alignment_check.baseline_metrics(held) is None, "proposal not baseline")


def test_orphan_growth_with_inventory_growth_stays_fail_and_hold(tmp_path):
    hf = [{"state": "NO_SOURCE_LINK", "artifact": f"synthetic/secret-{i}", "kind": "model"}
          for i in range(22)]
    hf += [{"state": "LINKED", "artifact": f"synthetic/linked-{i}", "kind": "model"}
           for i in range(100)]
    gh = [{"state": "HAS_TARGET", "repo": f"synthetic-{i}"} for i in range(119)]
    root = write_state(tmp_path, reconcile_fixture(hf, gh))
    baseline = Path(_write_baseline(tmp_path))
    before = baseline.read_bytes()
    state_before = (root / "state" / "reconcile.json").read_bytes()
    rc, held, raw = proposal(root, baseline)
    must(rc == 2 and held["verdict"] == "HOLD", "proposal remains held")
    must(held["comparison"]["regression_status"] == "REGRESSIONS_FOUND", "growth is not cure")
    must(any(r["metric"] == "orphaned_hf" for r in held["comparison"]["regressions"]), "orphan regression")
    must("synthetic/" not in raw and "synthetic-" not in raw, "no raw identifiers")
    must(baseline.read_bytes() == before, "unchanged baseline")
    must((root / "state" / "reconcile.json").read_bytes() == state_before, "unchanged state")
    must(alignment_check.main(["--state", str(root), "--baseline", str(baseline)]) == 1, "normal check fails")


def test_proposal_never_passes_even_when_comparison_improves(tmp_path):
    root = write_state(tmp_path, reconcile_fixture(
        [{"state": "LINKED"} for _ in range(107)],
        [{"state": "HAS_TARGET"} for _ in range(118)]))
    baseline = Path(_write_baseline(tmp_path))
    rc, held, _ = proposal(root, baseline)
    must(rc == 2 and held["verdict"] == "HOLD", "no pass even after improvement")
    must(held["comparison"]["regression_status"] == "NO_REGRESSIONS_DETECTED", "comparison separate")


def test_proposal_rejects_existing_output_and_input_aliases(tmp_path):
    root = write_state(tmp_path, reconcile_fixture())
    baseline = Path(_write_baseline(tmp_path))
    state = root / "state" / "reconcile.json"
    before = baseline.read_bytes()
    state_before = state.read_bytes()
    other = tmp_path / "existing.json"
    other.write_bytes(b"keep")
    for destination in (baseline, state, other):
        rc, report, _ = proposal(root, baseline, "--out", str(destination))
        must(rc == 2 and report["verdict"] == "HOLD", "destination refused")
    must(baseline.read_bytes() == before and state.read_bytes() == state_before, "inputs preserved")
    must(other.read_bytes() == b"keep", "report not overwritten")
    rc = alignment_check.main(["--state", str(root), "--baseline", str(baseline), "--out", str(baseline)])
    must(rc == 2 and baseline.read_bytes() == before, "normal input alias refused")


def test_proposal_missing_and_malformed_inputs_never_write_baseline(tmp_path):
    root = write_state(tmp_path, reconcile_fixture())
    missing = tmp_path / "missing.json"
    rc, report, _ = proposal(root, missing)
    must(rc == 2 and report["reason"] == "missing_or_malformed_inputs", "missing baseline")
    must(not missing.exists(), "no baseline created")
    baseline = Path(_write_baseline(tmp_path))
    baseline.write_text('{"metrics":{"orphaned_hf":21,"orphaned_hf":157}}', encoding="utf-8")
    before = baseline.read_bytes()
    rc, report, _ = proposal(root, baseline)
    must(rc == 2 and report["before"] is None, "duplicate JSON keys refused")
    must(baseline.read_bytes() == before, "malformed baseline unchanged")
    state = root / "state" / "reconcile.json"
    state.write_text('{"hf_to_source":[],"hf_to_source":[]}', encoding="utf-8")
    rc, report, _ = proposal(root, baseline)
    must(rc == 2 and report["after"] is None, "duplicate state keys refused")


def test_malformed_metrics_rejected_without_inventing_identity(tmp_path):
    broken = dict(BASELINE["metrics"], orphaned_hf=True)
    must(alignment_check.baseline_metrics({"metrics": broken}) is None, "bool not integer")
    duplicate = {"state": "LINKED", "artifact": "synthetic/same", "kind": "model"}
    must(alignment_check.current_metrics(reconcile_fixture([duplicate, duplicate])) is None, "duplicate typed identity")
    twin = dict(duplicate, kind="dataset")
    must(alignment_check.current_metrics(reconcile_fixture([duplicate, twin]))["hf_artifacts"] == 2, "typed twins retained")
    gh = {"repo": "synthetic-duplicate", "state": "HAS_TARGET"}
    must(alignment_check.current_metrics(reconcile_fixture(gh_rows=[gh, gh])) is None, "duplicate repo")
    must(alignment_check.current_metrics(reconcile_fixture(
        gh_rows=[gh, dict(gh, repo=gh["repo"].upper())])) is None, "case-insensitive duplicate GH repo")
    must(alignment_check.current_metrics(reconcile_fixture(
        hf_rows=[{"state": "UNKNOWN"}])) is None, "unexpected HF state")
    fixture = reconcile_fixture()
    fixture["orphaned_hf"] = [False]
    must(alignment_check.current_metrics(fixture) is None, "invalid gap row")


def test_cli_argument_error_does_not_echo_unknown_token(tmp_path):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            alignment_check.main(["--synthetic-private-token"])
        except SystemExit as exc:
            must(exc.code == 2, "argument error exit")
        else:
            raise AssertionError("argument error accepted")
    must("synthetic-private-token" not in err.getvalue(), "redacted stderr")


def test_current_metrics_rejects_negative(tmp_path):
    root = write_state(
        tmp_path,
        {"hf_to_source": [], "source_to_hf": [], "orphaned_hf": [-1]},
    )
    must((alignment_check.current_metrics(
        json.loads((root / "state" / "reconcile.json").read_text(encoding="utf-8"))
    ) is None), 'legacy regression assertion (original test)')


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
