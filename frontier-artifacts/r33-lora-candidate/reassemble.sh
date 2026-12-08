#!/bin/bash
# LAP135 r33 adapter reassembly (byte-exact target sha256 below)
set -e
cd "$(dirname "$0")/chunks"
cat r33_p*.b64 | tr -d "\n" | base64 -d > r33_lora_candidate_adapter.safetensors
echo "expect e5d5a9fc7a4441d20b82b8f8d60623a651cff0b4a8057af27339d5009075d2a4"
sha256sum r33_lora_candidate_adapter.safetensors
