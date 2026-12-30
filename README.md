<div align="center">

<a href="https://oldhands-caq7z.sprites.app"><img src="oldhands/static/art/share.jpg" alt="Oldhands. The machine makes a noise. Your teacher's voice answers. An old mechanic leans over a machine with one hand cupped behind his ear." width="100%"></a>

# Oldhands

**When I'm alone and a machine makes a noise I don't know,<br>Oldhands plays what my teacher said the last time it made that sound.**

### [Try it live](https://oldhands-caq7z.sprites.app) &nbsp; | &nbsp; [Get the Android app](https://github.com/Aaditya1273/Oldhands/releases/latest/download/oldhands.apk)

Fly.io Hack-mas. One Sprite. Never a made-up diagnosis.

</div>

**Video:** not recorded yet.

> **Status, Dec 30, 2026:** the site and the Android app are built and live. Deepgram is connected and working. Still missing: recordings of a real machine, the public samples, the Pinecone and Box connections, and any accuracy result. This note is updated as each part is done.

## See it in 60 seconds

These steps work once the samples are published.

1. Open the [live demo](https://oldhands-caq7z.sprites.app) and press **A known problem**. You hear the machine, then the teacher's real voice.
2. Press **A normal sound**. It says "Closest to a normal recording" and that this does not mean the machine is safe.
3. Press **A sound it does not know**. It says "No match recorded" and shows no guess.
4. Type an answer and press **Teach Oldhands**, then **Play it again**. A different recording of that sound is now recognised, for you only.
5. Open [/eval](https://oldhands-caq7z.sprites.app/eval) for the accuracy, including the failures.

## The problem

An experienced mechanic knows a machine by its sound. An apprentice hears the same noise and has nobody to ask when the teacher is away. The teacher already explained it once, but the words are gone.

## The loop

<table>
<tr>
<td width="33%"><img src="docs/art/ask.webp" alt="An apprentice alone at night holds a phone close to a noisy machine"></td>
<td width="33%"><img src="oldhands/static/art/teach.webp" alt="The old mechanic at home with tea, explaining something into a phone"></td>
<td width="33%"><img src="docs/art/hear.webp" alt="The apprentice smiles as a ribbon of tape with a sound wave streams from the phone"></td>
</tr>
<tr>
<td align="center"><b>1. You hear something new</b></td>
<td align="center"><b>2. Your teacher answers once</b></td>
<td align="center"><b>3. Next time, it knows</b></td>
</tr>
</table>

1. **Unknown sound.** Record 10 seconds. If nothing is close enough, Oldhands says so.
2. **Ask the teacher.** Record it three more times and send a link that works once. The teacher listens, answers by voice, and taps Normal or Problem. No login.
3. **Learn.** Deepgram writes down the words and the owner checks them. Oldhands then re-tests the sounds it already knew. If the new recordings would break an older sound, it holds them back and says why.
4. **Recognise.** Next time, it plays the teacher's own voice with the name, date and words.

It never writes a diagnosis. It repeats a confirmed answer or shows none.

## The app

The same screens on the site and in the Android app. These are pictures of the site at phone size, with test recordings.

<table>
<tr>
<td width="25%"><img src="docs/screens/home.webp" alt="Home screen with the headline and the mechanic"></td>
<td width="25%"><img src="docs/screens/library.webp" alt="Library screen with two test sounds marked ready"></td>
<td width="25%"><img src="docs/screens/recording.webp" alt="Recording screen with a round red button counting down and a ring that follows the sound"></td>
<td width="25%"><img src="docs/screens/result.webp" alt="Result screen: No match recorded, with an Ask my teacher button"></td>
</tr>
<tr>
<td align="center"><b>Open it</b></td>
<td align="center"><b>See what it knows</b></td>
<td align="center"><b>Record 10 seconds</b></td>
<td align="center"><b>No match, no guess</b></td>
</tr>
</table>

- **[Download the APK](https://github.com/Aaditya1273/Oldhands/releases/latest/download/oldhands.apk)** (Android 10 or newer). It is not on the Play Store, so Android asks you to allow it.
- **It shows the live site** and adds three things: a "Record a sound" shortcut when you hold the icon, Android's own microphone permission, and the share sheet for sending your teacher the link.
- **iPhone:** open the site in Safari, tap Share, then Add to Home Screen.
- It has been tested on an Android 15 emulator, not yet on a real phone. The code is in [`android/`](android).


## Why it needs a persistent Sprite

- **It has to remember.** Recordings, the teacher's voice, the database and the 118 MB sound model stay on the Sprite's disk between visits.
- **It is used a few times a week.** The Sprite sleeps when idle and wakes on a request. Two measured cold wakes took 5.9 and 7.6 seconds.
- **It listens locally.** The sound model runs on the Sprite's CPU, about 0.35 seconds for each recording, so machine sounds are not sent to a model provider.
- **It holds no keys.** Sprites connectors add the partner credentials outside the Sprite.

## What each connector does

| Connector | Job | If it is down |
|---|---|---|
| **Deepgram** | Writes down the teacher's spoken answer, including mixed languages | The voice is kept. The owner can retry or type the words |
| **Pinecone** | Finds the nearest confirmed sound for that machine | The Sprite searches its own copy, and the result says so |
| **Box** | Keeps every original recording and a database copy after each change, outside the Sprite | Uploads wait and are retried |

The app looks for connectors while it runs (`sprite-env connectors find`). **Deepgram has run through the real connector. Pinecone and Box are not connected yet**, so their code has only been tested against a stand-in gateway. Until then the Sprite does the search and keeps the recordings.

## How it fits together

```mermaid
flowchart LR
  A[Apprentice's phone] -- 10 s recording --> S
  T[Teacher's phone] -- one-time link --> S
  J[Judge's browser] -- samples and sandbox --> S
  subgraph Sprite[One Fly.io Sprite]
    S[FastAPI] --> F[ffmpeg: 48 kHz mono]
    F --> C[CLAP sound model on CPU]
    C --> M{Above the match limit?}
    S --- D[(SQLite and recordings)]
    M -- yes --> V[Play the teacher's voice]
    M -- no --> N[No match recorded]
  end
  S --> G[Sprites connector gateway]
  G --> DG[Deepgram]
  G --> P[Pinecone]
  G --> B[Box]
```

A recording is cut into three overlapping 5-second windows. Each becomes 512 numbers, which are averaged. The answer comes from the single nearest confirmed recording, and only if its similarity is above the limit.

## Results

**Accuracy has not been measured yet.** Until it is, the app uses a provisional limit of 0.90 and says so beside every result.

One practice run with household objects, not a machine, on Dec 30:

| What was recorded | Similarity (must be above 0.90) | What Oldhands did |
|---|---|---|
| A coin shaken in a glass, taught with 4 recordings, then asked again | 0.93 | Played the recorded voice |
| A different sound | 0.60 | "No match recorded" |
| A coin shaken in a steel bottle, 4 recordings that did not sound alike | 0.48 to 0.80 between them | Refused to learn it, and said why |

That is one right match and one right refusal. It shows the loop working and says nothing about accuracy.

**A simulation, not an accuracy result.** We took 32 real machine noises from the public ESC-50 set and simulated playing each one from a second phone, with a small speaker, room echo, background noise and a different starting point each time. The real sound model learned each noise from 4 recordings and was asked about a fifth.

| Simulated question | Result |
|---|---|
| Learned, then recognised | 30 of 32. An earlier run with different random conditions gave 27 of 32 |
| Matched a different kind of machine | 0 of 896 pairs |
| Matched another machine of the same kind | 4 of 96 pairs |

Every score is in [`docs/two_phones.txt`](docs/two_phones.txt). To run it again: `uv run python scripts/two_phones.py`

The method was fixed before any recording was made:

- **Go or no-go check:** 23 recordings of one machine: 18 of three known states and 5 sounds it was not taught. It passes only if one limit gives at least 5 of 6 known sounds right, 0 of 4 faults called normal, and at least 4 of 5 unknown sounds rejected.
- **Final test:** the limit is frozen, then 18 new recordings are made on a later day. The code refuses recordings made before the freeze.
- **Baseline:** a simple log-mel nearest-neighbour method runs on the same recordings.

After the final test, this rebuilds the table from the saved raw results:

```sh
uv run python -m oldhands.evaluate table
```

## For judges

Hack-mas has not published judging criteria that we could find. This table covers the official entry requirements and our own claims.

| Requirement or claim | Proof | Where | Check it |
|---|---|---|---|
| Runs on a Sprite | Live site | https://oldhands-caq7z.sprites.app/health | `curl https://oldhands-caq7z.sprites.app/health` |
| Uses at least one Sprites connector | Deepgram writes down the spoken answers. Pinecone and Box are not connected yet | `oldhands/partners.py` | `uv run pytest -q -k "partner or connector"` |
| There is an app too | Signed APK | [`android/`](android) | [Download it](https://github.com/Aaditya1273/Oldhands/releases/latest/download/oldhands.apk) |
| Built during Hack-mas | Commit dates | Git history | `git log --reverse --format='%ad %s'` |
| Public demo without login | Works at phone size with no microphone | `tests/test_browser.py` | `uv run pytest -q -k judge` |
| Never shows a guess below the limit | One function decides what is shown | `match()` in `oldhands/library.py` | `uv run pytest -q -k "limit and not rate"` |
| Learns from the teacher, then recognises | Whole loop in a real browser | `tests/test_browser.py` | `uv run pytest -q -k whole_loop` |
| Holds back answers that break older sounds | Re-test before use | `retest()` in `oldhands/library.py` | `uv run pytest -q -k held` |
| The sandbox cannot change the library | Tables compared before and after | `tests/test_product.py` | `uv run pytest -q -k sandbox` |
| Sound model matches the original | Compared with LAION's PyTorch model on 3 synthetic clips | `scripts/check_model.py` | See the note at the top of that file |
| Can be restored from Box | Tested with the stand-in gateway only | `oldhands/backup.py` | `uv run pytest -q -k restore` |
| Accuracy | **Not measured yet** | [/eval](https://oldhands-caq7z.sprites.app/eval) | `uv run python -m oldhands.evaluate table` |

The sounds in the automated tests are made by code. They show that the software works, not that it recognises real machines.

## Set up

You need [uv](https://docs.astral.sh/uv/) and ffmpeg.

```sh
uv sync
scripts/fetch_model.sh                     # 118 MB, checked against a fixed SHA-256
uv run python -m oldhands.auth             # type a passcode of 12 or more characters
OLDHANDS_INSECURE=1 uv run uvicorn oldhands.app:app --port 8080
```

Run the tests:

```sh
uv run playwright install chromium
uv run pytest -q -n auto
```

Deploy to your own Sprite with `scripts/deploy.sh <org> <sprite>`, then add the connectors in the Fly dashboard. Recover from Box with `python -m oldhands.backup restore <new-empty-folder>`. It never overwrites a folder that has files in it.

Build the Android app with `./gradlew assembleRelease` inside [`android/`](android). It needs JDK 17 and the Android SDK.

## Safety

- "No match" and "normal" both say that the machine may still be unsafe.
- The owner signs in with a passcode, stored only as a scrypt hash. Changes from other sites are refused.
- The teacher's link is random, works once and expires after 48 hours. Only its hash is stored. The secret part is never sent in a web address, so it stays out of logs.
- Uploads are limited by type, size and length. Public pages are rate limited. Partner calls have daily limits.
- Logs hold the route, status and time. They hold no names, ids, addresses or links.

## Limitations

- No real machine has been tested yet. So far there is only the practice run and the simulation above.
- The Android app has not been tried on a real phone.
- Phones may process sound even when asked not to. The app shows what the phone reported.
- Room noise, distance and a different phone can change the result.
- Two machines of the same kind can sound alike. In the simulation, 4 of 96 such pairs matched.
- The planned test is small, so results are shown as counts.
- Box connectors do not allow deletion. After a delete, the app lists the Box files that the owner must remove by hand.
- Rate limits and the sign-in lock are shared by all visitors, so someone could slow the public pages or block new sign-ins for 15 minutes.

## Consent

A teacher's voice is public only if they allow it. On the one-time link they choose this themselves, and the owner cannot switch it on for them. A new recording needs new permission. Sandbox text stops working after an hour and is deleted the next time the app does any background work. A visitor's voice never leaves their browser.

## Credits

Simulation sounds: [ESC-50](https://github.com/karolpiczak/ESC-50) by Karol J. Piczak (CC BY-NC). They are downloaded when the simulation runs and are not included here. Sound model: [LAION CLAP](https://huggingface.co/laion/clap-htsat-unfused) (Apache-2.0), using the [ONNX conversion by Xenova](https://huggingface.co/Xenova/clap-htsat-unfused). Typeface: Barlow (SIL Open Font License). The logo and pictures were made with Codex image generation. They are illustrations and do not show a real teacher.
