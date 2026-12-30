#!/bin/sh
# Deploy the committed code to a Sprite. Usage: scripts/deploy.sh <org> <sprite>
# Recordings live in /home/sprite/data and are never touched.
set -eu
[ $# -eq 2 ] || { echo "usage: $0 <org> <sprite>" >&2; exit 2; }
cd "$(dirname "$0")/.."
PATH="$PATH:$HOME/.fly/bin"; ORG=$1; SPRITE=$2
[ -z "$(git status --porcelain)" ] || { echo "Commit first: only committed code is deployed." >&2; exit 1; }
TAR=.local/release.tar.gz; mkdir -p .local; trap 'rm -f "$TAR"' EXIT
git archive --format=tar.gz -o "$TAR" HEAD
fly sprites file push -o "$ORG" -s "$SPRITE" "$TAR" /tmp/release.tar.gz
fly sprites exec -o "$ORG" -s "$SPRITE" --no-stdin --timeout 4m -- bash -lc '
  set -eu
  mkdir -p ~/app ~/data
  # Remove old code only. The virtualenv and model are kept so a deploy is quick.
  find ~/app -mindepth 1 -maxdepth 1 ! -name .venv ! -name models -exec rm -rf {} +
  tar -xzf /tmp/release.tar.gz -C ~/app
  cd ~/app
  T=$(date +%s); step() { echo "$(($(date +%s) - T))s  $1"; }
  (scripts/fetch_model.sh; step "model ready") & MODEL=$!
  uv sync --frozen --no-dev --group sprite --python 3.13 -q; step "packages ready"
  # The Ubuntu ffmpeg package pulls in 150 others. This one is a single file, pinned in uv.lock.
  sudo ln -sf "$(.venv/bin/python -c "import imageio_ffmpeg as f; print(f.get_ffmpeg_exe())")" /usr/local/bin/ffmpeg
  ffmpeg -version | head -1
  wait $MODEL
'
fly sprites services register -o "$ORG" "$SPRITE" http --port 8080 --protocol http --restart always \
  --cwd /home/sprite/app -e OLDHANDS_DATA=/home/sprite/data -- \
  /home/sprite/app/.venv/bin/python -m uvicorn oldhands.app:app --host 0.0.0.0 --port 8080 --no-access-log
# Registering an unchanged service may not restart it, and the code has changed.
fly sprites services restart -o "$ORG" "$SPRITE" http
fly sprites services status -o "$ORG" "$SPRITE" http
