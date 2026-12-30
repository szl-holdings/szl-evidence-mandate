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
an explicit, separately reviewed act: --update-baseline now emits an aggregate
HOLD proposal only (exit 2), never a writable baseline. A trusted maintainer
must verify the original observations and prepare a separately reviewed change.
"""

from __future__ import annotations

import argparse
import hashlib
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
HF_STATES = {"LINKED", "NO_SOURCE_LINK", "BROKEN_SOURCE_LINK", "SOURCE_ARCHIVED"}
GH_STATES = {"HAS_TARGET_WITH_MISSING", "HAS_TARGET", "CLAIMED_TARGET_MISSING",
             "NO_PUBLISHED_TARGET", "NOT_A_PUBLISHER"}


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def _reject_constant(_value):
    raise ValueError("invalid JSON constant")


def read_json_evidence(path):
    """Read once; return decoded object and digest of the exact input bytes."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return None, None
    digest = hashlib.sha256(raw).hexdigest()
    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object,
                         parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return None, digest
    return obj, digest


def load_json(path):
    return read_json_evidence(path)[0]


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
        return len(value) if (isinstance(value, list) and
                              all(isinstance(row, dict) for row in value)) else None

    # The producer carries typed HF identities and GitHub repo names. Older
    # state-only fixtures remain supported; supplied identities must be valid
    # and unique, without collapsing distinct kinds sharing a textual ID.
    seen_gh = set()
    seen_hf = set()
    claimed = 0
    for row in rows_gh:
        if (not isinstance(row, dict) or not isinstance(row.get("state"), str)
                or row["state"] not in GH_STATES):
            return None
        if "repo" in row:
            ident = row["repo"]
            if not isinstance(ident, str) or not ident.strip() or ident.lower() in seen_gh:
                return None
            seen_gh.add(ident.lower())
        if row["state"] == "CLAIMED_TARGET_MISSING":
            claimed += 1
    for row in rows_hf:
        if (not isinstance(row, dict) or not isinstance(row.get("state"), str)
                or row["state"] not in HF_STATES):
            return None

        if "artifact" in row or "kind" in row:
            ident, kind = row.get("artifact"), row.get("kind")
            if (not isinstance(ident, str) or not ident.strip()
                    or not isinstance(kind, str) or not kind.strip()
                    or (kind, ident) in seen_hf):
                return None
            seen_hf.add((kind, ident))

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
    if any(type(v) is not int or v < 0 for v in metrics.values()):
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
        if type(value) is not int or value < 0:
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


def _proposal(current, baseline, reconcile_sha256, baseline_sha256):
    """A durable HOLD envelope; intentionally not a usable baseline schema."""
    report = {
        "schema": "szl.alignment-repin-proposal/v1",
        "verdict": "HOLD",
        "release_admission": "HOLD",
        "observation_authority": "UNVERIFIED",
        "provenance": {
            "method": "offline supplied reconciliation and pinned baseline",
            "reconcile_sha256": reconcile_sha256,
            "baseline_sha256": baseline_sha256,
        },
        "before": baseline,
        "after": current,
        "comparison": None,
        "reason": "independent_observation_and_maintainer_review_required",
    }
    if current is None or baseline is None:
        report["reason"] = "missing_or_malformed_inputs"
    else:
        regressions, improvements = compare(current, baseline)
        report["comparison"] = {"regression_status": ("REGRESSIONS_FOUND" if regressions
                                                    else "NO_REGRESSIONS_DETECTED"),
                                "regressions": regressions,
                                "improvements": improvements}
    return report


def _aliases(destination, inputs):
    """Avoid an accidental output overwrite of the input files, even via links."""
    destination = Path(destination)
    for source in inputs:
        source = Path(source)
        if destination.resolve() == source.resolve():
            return True
        if destination.exists() and source.exists() and destination.samefile(source):
            return True
    return False


class _FixedParser(argparse.ArgumentParser):
    def error(self, _message):
        self.exit(2, "invalid alignment-check arguments\n")


def main(argv=None):
    parser = _FixedParser(
        prog="alignment_check.py",
        description="fail-closed alignment check against a pinned baseline"
    )
    parser.add_argument("--state", type=Path, required=True,
                        help="audit output directory holding state/reconcile.json")
    parser.add_argument("--baseline", type=Path, required=True,
                        help="pinned baseline JSON with a metrics object")
    parser.add_argument("--out", type=Path, default=None,
                        help="write verdict JSON (proposal mode exclusively creates a new report)")
    parser.add_argument("--update-baseline", action="store_true",
                        help="emit aggregate HOLD proposal, never change baseline (exit 2)")
    args = parser.parse_args(argv)

    reconcile_path = Path(args.state) / "state" / "reconcile.json"
    reconcile, reconcile_sha256 = read_json_evidence(reconcile_path)
    baseline_doc, baseline_sha256 = read_json_evidence(args.baseline)
    current = current_metrics(reconcile)
    baseline = baseline_metrics(baseline_doc)
    if args.update_baseline:
        verdict = _proposal(current, baseline, reconcile_sha256, baseline_sha256)
    elif current is None:
        verdict = {
            "verdict": "ABSTAIN",
            "reason": "missing_or_malformed_state",
            "state_path": str(reconcile_path),
        }
    elif baseline is None:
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
    if args.out is not None:
        try:
            if _aliases(args.out, (args.baseline, reconcile_path)):
                raise ValueError("input alias")
            if args.update_baseline:
                # Never overwrite even a preexisting unrelated report or symlink.
                with args.out.open("x", encoding="utf-8", newline="\n") as out:
                    out.write(text + "\n")
            else:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(text + "\n", encoding="utf-8")
        except (OSError, ValueError, RuntimeError):
            if args.update_baseline:
                verdict["reason"] = "report_destination_unavailable"
            else:
                verdict = {"verdict": "ABSTAIN", "reason": "report_destination_unavailable"}
            print(json.dumps(verdict, indent=1, sort_keys=True))
            return 2

    print(text)
    return {"PASS": 0, "FAIL": 1}.get(verdict["verdict"], 2)


if __name__ == "__main__":
    sys.exit(main())
