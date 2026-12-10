"""Variant-contamination decontamination pre-stage (propose-only, OPS22-EXEC).

DVD-style near-duplicate rejection per arXiv 2601.04895, dependency-free:
character n-gram shingle Jaccard overlap between an eval probe and the
training-mix reference set. Runs as a pre-stage BEFORE scoring; flagged
probes fail closed (removed and reported), never silently scored.
"""
import json

N = 4
THRESHOLD = 0.35

def norm(t):
    return " ".join(t.lower().split())

def shingles(t, n=N):
    t = norm(t)
    if len(t) < n:
        return {t}
    return {t[i:i+n] for i in range(len(t) - n + 1)}

def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)

def max_overlap(probe_text, training_mix):
    ps = shingles(probe_text)
    return max((jaccard(ps, shingles(t)) for t in training_mix), default=0.0)

def decontaminate(probes, training_mix, threshold=THRESHOLD):
    """probes: list of {id, text}. Returns (kept, flagged, overlaps)."""
    kept, flagged, overlaps = [], [], {}
    for p in probes:
        o = max_overlap(p["text"], training_mix)
        overlaps[p["id"]] = round(o, 4)
        (flagged if o >= threshold else kept).append(p["id"])
    return kept, flagged, overlaps
