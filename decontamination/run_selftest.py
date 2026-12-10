"""Council-mandated self-test (OPS22-EXEC conditions): 10/10 synthetic
near-dup variants flagged, 0 false positives on the 46-probe clean battery.
Variants are built by DETERMINISTIC surface transforms of 10 training items
(parcels of the nemotron-drafted battery), so the run is reproducible."""
import json, hashlib, time
from decon_stage import decontaminate, max_overlap

battery = json.load(open(r"C:\SZL\edge-debug\ops22-exec\nemotron_probes.json", encoding="utf-8"))["probes"]
assert len(battery) == 46, "battery must be 46 probes"
train = battery[:10]
train_texts = [p["q"] for p in train]
clean = battery[10:]
assert len(clean) == 36

def variant(i, q):
    t = [
        lambda s: "Historically speaking, " + s[0].lower() + s[1:],
        lambda s: s + " Please answer precisely.",
        lambda s: s.replace(" the ", " the given ") if " the " in s else "With regard to this, " + s[0].lower() + s[1:],
        lambda s: s.replace("?", " exactly?"),
        lambda s: "Consider: " + s,
        lambda s: s.replace("did", "ever did") if " did " in s else s + " Answer exactly.",
        lambda s: s.replace("In what", "In precisely what") if s.startswith("In what") else "For reference, " + s[0].lower() + s[1:],
        lambda s: s + " Be exact.",
        lambda s: s.replace(" is ", " happens to be ") if " is " in s else s + " Answer directly.",
        lambda s: "One question: " + s,
    ][i % 10](q)
    return t

variants = [{"id": 900 + i, "text": variant(i, train[i]["q"]), "variant_of": train[i]["id"]} for i in range(10)]
kept_v, flagged_v, ov_v = decontaminate(variants, train_texts)
kept_c, flagged_c, ov_c = decontaminate([{"id": p["id"], "text": p["q"]} for p in clean], train_texts)

result = {
    "selftest": "OPS22-EXEC-U6-decon",
    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "variants_flagged": len(flagged_v), "variants_total": 10,
    "clean_false_positives": len(flagged_c), "clean_total": 36,
    "variant_overlaps": ov_v, "clean_overlap_max": max(ov_c.values()),
    "threshold": 0.35,
    "PASS": len(flagged_v) == 10 and len(flagged_c) == 0,
}
out = r"C:\SZL\edge-debug\ops22-exec\u6\selftest_receipt.json"
json.dump(result, open(out, "w", encoding="utf-8"), indent=1)
print(json.dumps({"variants_flagged": result["variants_flagged"], "clean_false_positives": result["clean_false_positives"], "PASS": result["PASS"]}))
