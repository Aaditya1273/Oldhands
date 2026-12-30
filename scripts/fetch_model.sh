#!/bin/sh
# Download the CLAP audio encoder (ONNX), pinned by commit and SHA-256. Safe to re-run.
set -eu
cd "$(dirname "$0")/.."
mkdir -p models
SHA=$(cat scripts/model.sha256)
OUT=models/clap_audio.onnx
URL=https://huggingface.co/Xenova/clap-htsat-unfused/resolve/c28f2883575e590e04d3146ff0713c2448d691ba/onnx/audio_model.onnx
ok() { [ -f "$1" ] && [ "$(sha256sum "$1" | cut -d' ' -f1)" = "$SHA" ]; }
ok "$OUT" && { echo "model ok"; exit 0; }
n=0
until curl -fsSL -C - --speed-limit 1000 --speed-time 30 -o "$OUT.part" "$URL"; do
  n=$((n + 1)); [ "$n" -lt 8 ] || { echo "download failed" >&2; exit 1; }; sleep 2
done
ok "$OUT.part" || { echo "checksum mismatch, not installing" >&2; exit 1; }
mv "$OUT.part" "$OUT"
echo "model ok"
