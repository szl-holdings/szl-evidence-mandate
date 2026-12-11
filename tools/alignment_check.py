"""Scheduled dual-org alignment checker (GitHub <-> Hugging Face).

Compares the current reconcile stage output (state/reconcile.json) against a
committed, provenance-pinned baseline and emits a fail-closed verdict:

* PASS (exit 0): every metric at or below its pinned baseline value.
* FAIL (exit 1): any gap metric grew, or any inventory total shrank.
* ABSTAIN (exit 2): inputs missing or malformed; nothing was examined.

No network access, no wall clock, no secrets: the tool only reads JSON files
written by the read-only audit stages. Gap metrics that improve are recorded
but never change the verdict, so remediating an alignment gap can only turn a
scheduled run green, never silently re-baseline it. Re-pinning the baseline is
an explicit, reviewable act: run with --update-baseline and commit the diff.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

GAP_METRICS = (
    "orphaned_hf",
    "orphaned_repo_claims",
    "claimed_target_missing",
    "version_drift",
    "naming_inconsistencies",
    "schema_version_skew",
)
INVENTORY_METRICS = ("hf_artifacts", "github_repos")
ALL_METRICS = GAP_METRICS + INVENTORY_METRICS


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def current_metrics(reconcile):
    """Extract comparable metrics; return None on any malformed input."""
    if not isinstance(reconcile, dict):
        return None
    rows_hf = reconcile.get("hf_to_source")
    rows_gh = reconcile.get("source_to_hf")
    if not isinstance(rows_hf, list) or not isinstance(rows_gh, list):
        return None

    def list_len(key):
        value = reconcile.get(key)
        return len(value) if isinstance(value, list) else None

    claimed = 0
    for row in rows_gh:
        if not isinstance(row, dict) or not isinstance(row.get("state"), str):
            return None
        if row["state"] == "CLAIMED_TARGET_MISSING":
            claimed += 1
    for row in rows_hf:
        if not isinstance(row, dict) or not isinstance(row.get("state"), str):
            return None

    metrics = {
        "orphaned_hf": list_len("orphaned_hf"),
        "orphaned_repo_claims": list_len("orphaned_repo_claims"),
        "claimed_target_missing": claimed,
        "version_drift": list_len("version_drift"),
        "naming_inconsistencies": list_len("naming_inconsistencies"),
        "schema_version_skew": list_len("schema_version_skew"),
        "hf_artifacts": len(rows_hf),
        "github_repos": len(rows_gh),
    }
    if any(not isinstance(v, int) or v < 0 for v in metrics.values()):
        return None
    return metrics


def baseline_metrics(baseline):
    if not isinstance(baseline, dict):
        return None
    metrics = baseline.get("metrics", baseline)
    if not isinstance(metrics, dict):
        return None
    out = {}
    for name in ALL_METRICS:
        value = metrics.get(name)
        if not isinstance(value, int) or value < 0:
            return None
        out[name] = value
    return out


def compare(current, baseline):
    regressions = []
    improvements = []
    for name in ALL_METRICS:
        cur = current[name]
        base = baseline[name]
        if name in INVENTORY_METRICS:
            if cur < base:
                regressions.append(
                    {"metric": name, "baseline": base, "current": cur,
                     "reason": "inventory shrank"}
                )
            elif cur > base:
                improvements.append({"metric": name, "baseline": base,
                                     "current": cur})
        else:
            if cur > base:
                regressions.append(
                    {"metric": name, "baseline": base, "current": cur,
                     "reason": "gap grew"}
                )
            elif cur < base:
                improvements.append({"metric": name, "baseline": base,
                                     "current": cur})
    return regressions, improvements


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="fail-closed alignment check against a pinned baseline"
    )
    parser.add_argument("--state", type=Path, required=True,
                        help="audit output directory holding state/reconcile.json")
    parser.add_argument("--baseline", type=Path, required=True,
                        help="pinned baseline JSON with a metrics object")
    parser.add_argument("--out", type=Path, default=None,
                        help="write the verdict JSON here (default: stdout only)")
    parser.add_argument("--update-baseline", action="store_true",
                        help="re-pin the baseline to the current metrics and exit 0")
    args = parser.parse_args(argv)

    reconcile_path = Path(args.state) / "state" / "reconcile.json"
    reconcile = load_json(reconcile_path)
    current = current_metrics(reconcile)
    if current is None:
        verdict = {
            "verdict": "ABSTAIN",
            "reason": "missing_or_malformed_state",
            "state_path": str(reconcile_path),
        }
    elif args.update_baseline:
        payload = {
            "provenance": "re-pinned by tools/alignment_check.py --update-baseline",
            "metrics": {k: current[k] for k in ALL_METRICS},
        }
        Path(args.baseline).write_text(
            json.dumps(payload, indent=1, sort_keys=True) + chr(10),
            encoding="utf-8",
        )
        verdict = {"verdict": "PASS", "baseline_re_pinned": payload["metrics"]}
    else:
        baseline = baseline_metrics(load_json(Path(args.baseline)))
        if baseline is None:
            verdict = {
                "verdict": "ABSTAIN",
                "reason": "missing_or_malformed_baseline",
                "baseline_path": str(args.baseline),
                "current": current,
            }
        else:
            regressions, improvements = compare(current, baseline)
            verdict = {
                "verdict": "FAIL" if regressions else "PASS",
                "checked": len(ALL_METRICS),
                "regressions": regressions,
                "improvements": improvements,
                "baseline": baseline,
                "current": current,
            }

    text = json.dumps(verdict, indent=1, sort_keys=True)
    print(text)
    if args.out is not None:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + chr(10), encoding="utf-8")
    return {"PASS": 0, "FAIL": 1}.get(verdict["verdict"], 2)


if __name__ == "__main__":
    sys.exit(main())
