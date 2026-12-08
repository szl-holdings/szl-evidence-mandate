# SZL Frontier Artifacts (LAP135 no-spend consolidation)

Owner directive 2026-12-08: "why do we have spend money to showcase what we have done find another way and execute".
HF org storage is quota-blocked (paid Xet required for private binary); this repo consolidates the estate's key
weight artifacts through FREE GitHub storage instead. Zero spend.

## Contents: r33 lora_candidate (the closest-ever frontier challenger)

- Frontier rung r33 (run r33_20261207T023719Z), the estate's closest-ever candidate against the locked gate:
  overall 0.9271 vs 0.9322 gate (11 RED rungs; incumbent r20-shrink25 retained).
- File: r33_lora_candidate_adapter.safetensors, 31,465,896 bytes
- sha256: e5d5a9fc7a4441d20b82b8f8d60623a651cff0b4a8057af27339d5009075d2a4
- Stored as 61 base64-text chunks (r33_p00.b64 .. r33_p60.b64, 512 KiB raw each) + manifest.json with per-chunk sha256.

## Reassemble

```bash
cd chunks
cat r33_p*.b64 | tr -d "\n" | base64 -d > r33_lora_candidate_adapter.safetensors
sha256sum r33_lora_candidate_adapter.safetensors
# expect: e5d5a9fc7a4441d20b82b8f8d60623a651cff0b4a8057af27339d5009075d2a4
```

Then load with peft: PeftModel.from_pretrained(base Qwen3.5-9B, dir with adapter_model.safetensors + adapter_config.json).
Note: eval harness v3 remaps unsuffixed/no-language_model adapter keys onto live peft module names (see dojo eval_gate_v3.py fix note).

## Provenance

- Trained on the Blackwell estate box (dojo), receipted in the SZLHOLDINGS/wave-logs mesh (HF dataset, text-only free tier).
- LAP144 doctrine: frontier-ladder lineage is never consolidated to paid storage; this free GitHub route satisfies
  "take what we need and consolidate" at zero cost.
- LAP135: r30f verdicts (all RED, incumbent retained) receipted separately; this repo is the weights showcase.
