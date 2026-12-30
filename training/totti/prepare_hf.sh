#!/bin/sh
# Assemble the Hugging Face upload folder for ToTTI v1 (decision 0064): the five CTranslate2
# files the app loads, checked against the SHA-256 the app expects, and the model card as
# README.md. Nothing is uploaded here: the upload is done by hand (training/totti/PUBLISH.md).
#
#   sh training/totti/prepare_hf.sh        (from the repo root)
set -eu

src=data/models/opus-mt-en-it-totti-v1-ct2
out=data/hf-upload/totti-en-it

[ -f "$src/model.bin" ] || { echo "missing $src: ToTTI v1 is not on this Mac" >&2; exit 1; }
rm -rf "$out"
mkdir -p "$out"
for f in config.json model.bin shared_vocabulary.json source.spm target.spm; do
  cp "$src/$f" "$out/$f"
done
cp training/totti/MODEL_CARD.md "$out/README.md"

# The digests the app checks after its download (parola.totti.translator.TOTTI_SHA256).
uv run python -c "
import hashlib, sys
from pathlib import Path
from parola.totti.translator import TOTTI_SHA256
bad = [f for f, d in TOTTI_SHA256.items()
       if hashlib.sha256(Path('$out', f).read_bytes()).hexdigest() != d]
sys.exit(f'SHA-256 mismatch: {bad}' if bad else 0)
"
echo "ready: $out"
ls -l "$out"
