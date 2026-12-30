# Oldhands plan

> When I'm alone and a machine makes a noise I don't know, Oldhands plays what my teacher said the last time it made that sound.

It is the apprentice's personal agent. It never generates a diagnosis.

**Core loop, never cut:** unknown sound → ask the teacher → learn his answer → recognise it next time, in his real voice.

**Our deadline:** evening of Dec 31 IST. **Official close:** Jan 1, 11:59 PM Pacific (Jan 2, 1:29 PM IST).

## Decisions fixed before any data was recorded

- Machine: one machine. States: `normal`, `problem_a`, `problem_b`. (Changed on Dec 30, before any clip was recorded: it said one bicycle with `brake_rub` and `card_spokes`. The numbers and the pass rule did not change.)
- A query matches its **single nearest library clip** by cosine similarity. No centroids, no voting.
- "Above the threshold" means strictly greater than.
- The gate threshold sweep is 0.50 to 0.99 in steps of 0.01.
- Gate pass: one threshold with ≥5/6 known correct, 0/4 faults matched as normal, ≥4/5 unknowns rejected. This rule is never weakened.
- Re-recorded clips are kept and counted in the gate output, not hidden.

## Phases

| # | Phase | Done when | Target (IST) |
|---|---|---|---|
| 1 | Sound gate | 23 real clips scored, result printed. **Stop for "BUILD"** | Dec 29 |
| 2 | Teach and ask | A taught fault plays the real voice back | Dec 29 |
| 3 | Learning loop | One-time link → answer → recognised, regression passes | Dec 30 |
| 4 | Judge demo | Home page works in 60 s with no mic or login | Dec 30 |
| 5 | Design | Screenshots clean at 390 px and 1440 px, WCAG 2.2 AA | Dec 30 |
| 6 | Proof | `/eval` built from new Dec 30 clips at a frozen threshold | Dec 30 |
| 7 | Production | Limits, retries, backup and restore tested, cold wake tested | Dec 31 |
| 8 | README, submission pack, final audit | Every claim has a command that verifies it | Dec 31 |

If time runs short, cut polish and extra demo samples. Never cut the core loop or the honest numbers.

## Needed from the owner

1. Fly.io login, and approval of the Sprite (cost below).
2. Dec 29: 23 clips on a phone, about 20 minutes with the machine.
3. Connectors for Deepgram, Pinecone and Box, created in the Fly dashboard (Phase 2).
4. The mechanic: one real spoken answer per fault, with his consent to publish.
5. Dec 30: new test clips, recorded fresh, for `/eval`.
6. Approval before anything is posted, submitted or made public.

## Facts from the official docs that shape the build (read Dec 29)

- **Sprites 2, region `iad` only.** An idle Sprite suspends after 30 s. A request wakes it, and registered services restart.
- **Web server:** a service named `http` on port 8080 answers at the Sprite URL. It is private until `--url-auth public`.
- **Connectors:** found at runtime with `sprite-env connectors find <name>`. Calls go to `http://sprite.internal/v1/gateway/...` with no credential. Access is deny-by-default.
- **Deepgram connector:** prerecorded `/v1/listen` only, 32 MB body limit. Saving the key runs a small paid test.
- **Pinecone connector:** vector upsert and query by index name. Indexes cannot be deleted through it.
- **Box connector:** read and upload, 50 MiB limit. **It does not forward deletes.** See risks.
- **Restore** replaces the whole filesystem, so it is a manual recovery step and never runs on wake.

## Cost control

- Free plan: $1 credit for 7 days without a card, or $5 a month with one. Past $5 the account moves to paid billing for the whole month.
- So the Sprite gets a hard monthly spend limit below $5 before it is made public.
- Paid partner calls get a daily cap in the app (Phase 7).

## Model

- CLAP `laion/clap-htsat-unfused` (Apache-2.0), audio encoder only, on CPU with ONNX Runtime.
- The ONNX file is the conversion in `Xenova/clap-htsat-unfused`, pinned by commit and SHA-256. That repo names the LAION model as its base but declares no licence of its own.
- Check: compare our embeddings with the original PyTorch model on the same audio before trusting it.
- If CLAP fails the gate: YAMNet, once, same clips, same rule.

## Risks

| Risk | Plan |
|---|---|
| Phone ignores "noise suppression off" and removes the very sound we need | Save the settings the browser actually applied and show them on screen |
| Test clips recorded seconds after library clips look too easy | Stop the machine and move the phone between library and test takes. Say so in limitations |
| Gate threshold is chosen on the gate's own test clips | Treat the gate as go/no-go only. Report accuracy only on Dec 30 clips |
| Box deletes are not possible through the connector | Delete everywhere else at once, list the Box file as "needs manual deletion", and never claim it is gone |
| Judges ask "where is the agent?" | Show what it does alone: recognises, refuses to guess, asks, learns, re-tests itself before trusting new clips |
| Very small test set | Print counts, not just percentages |

## Status (Dec 29, evening)
- Phases 2 to 5 and 7 are built, tested with computer-made sounds, and live. The owner asked for this before the sound gate had run.
- The gate rule is unchanged. No accuracy is claimed until it passes on real recordings.
- Not done, and only possible with the owner: 23 gate clips, the three connectors, the teacher's answers, 4 demo samples, 18 later clips for `/eval`.
- Changed from the first plan: Box gets a database copy after every change to the library, not once a day.

## Phase 1 status (Dec 29)
- Live: https://oldhands-caq7z.sprites.app (Sprite `oldhands`, 2 CPUs, 4 GB, $4 monthly spend limit).
- Model check: features and embeddings match the original PyTorch CLAP, cosine 1.000000 on 3 synthetic clips (`scripts/check_model.py`).
- 24 unit/API tests pass locally and on the Sprite. 2 browser tests pass locally and against the live site with a fake microphone.
- Embedding on the Sprite: about 0.35 s per clip, 406 MB peak. One cold wake measured: 5.9 s.
- **The sound gate has not been run.** It needs 23 real recordings.
