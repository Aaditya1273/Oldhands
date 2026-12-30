# Oldhands

Plays what the teacher said the last time a machine made that sound. Read `PLAN.md` first.

## Never
- Generate or guess a diagnosis. Below the threshold, show no label.
- Invent results, recordings, users or quotes.
- Put API keys in code, logs, git or the Sprite. Partners are reached only through Sprites connectors.
- Weaken the gate rule, or tune on test clips.
- Post, submit, publish the repo or spend money without asking the owner.
- Restore a checkpoint automatically.

## Stack
FastAPI, Jinja templates, small vanilla JS, SQLite, NumPy, ONNX Runtime, ffmpeg. One Fly.io Sprite. Keep it small.

## Commands
- Install: `uv sync`
- Model: `scripts/fetch_model.sh`
- Test: `uv run pytest -q`
- Run: `OLDHANDS_INSECURE=1 uv run uvicorn oldhands.app:app --port 8080`
- Set passcode: `uv run python -m oldhands.auth`
- Gate: `uv run python -m oldhands.gate`
- Accuracy: `uv run python -m oldhands.evaluate freeze|run|table`
- Restore from Box: `uv run python -m oldhands.backup restore <new-empty-folder>`
- Deploy: `scripts/deploy.sh <org> <sprite>`

## Conventions
- Save the raw recording before doing anything that can fail.
- Clip ids come from the client, so a retried upload is the same clip.
- Commit after each phase with an honest message.
