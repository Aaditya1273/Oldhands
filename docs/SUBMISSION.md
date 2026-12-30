# Submission pack

Nothing here has been posted or submitted. The owner does both.

## Form answer (two sentences)

> Oldhands is an apprentice's agent that listens to a machine for 10 seconds and plays back what their teacher said, in the teacher's real voice, the last time it made that sound. When it does not recognise a sound it refuses to guess, helps ask the teacher with a one-time link, and tests itself before using the new answer.

## Form fields

| Field | Answer |
|---|---|
| Agent name | Oldhands |
| Connectors | Deepgram, Pinecone, Box. List only the ones that are connected and shown as "Working" on `/setup` |
| Public demo URL | https://oldhands-caq7z.sprites.app |
| Android app | https://github.com/Aaditya1273/Oldhands/releases/latest/download/oldhands.apk |
| Public GitHub repo | https://github.com/Aaditya1273/Oldhands |
| Fly account email | Fill in only if it differs from the contact email |
| Social post link | Paste after posting |
| Notes for judges | "Start on the home page. No login or microphone is needed. Accuracy, failures and sample counts are on /eval." |

Official close: Jan 1, 11:59 PM Pacific, which is Jan 2, 1:29 PM IST. Our own deadline: evening of Dec 31 IST.

## Social post (draft)

> My teacher can tell what is wrong with a machine by its sound. I can't yet.
> So I built Oldhands for Hack-mas: it listens for 10 seconds and plays what he said the last time it made that noise. If it doesn't know, it says so and asks him.
> Runs on one @flydotio Sprite, with Deepgram, Pinecone and Box connectors.
> https://oldhands-caq7z.sprites.app

Check every sentence is true for you before posting. Change the first two lines if they are not.

## Video script (75 seconds)

| Time | Picture | Words |
|---|---|---|
| 0–8 s | You alone beside the machine. The noise starts | "I'm alone, and it's making a noise I don't know." |
| 8–20 s | Phone, one tap, 10-second recording (cut short) | "Oldhands listens for ten seconds." |
| 20–32 s | The teacher's voice plays. Keep the sound clean, say nothing | *(the teacher's real voice)* |
| 32–42 s | A new noise. "No match recorded" | "It doesn't know this one, so it says so. It never guesses." |
| 42–55 s | Send the link. The teacher listens, answers, taps Problem | "I send him a link. He listens and answers once. No app, no login." |
| 55–66 s | Record the same noise again. His new answer plays | "Next time, it knows." |
| 66–75 s | `/eval`, then the URL | Read the real counts from the page. "One Sprite. It sleeps when I don't need it." |

Film real use only. Do not act out a result that the app did not give.

## Checklist

- [ ] Sound check passed on 23 real recordings (`python -m oldhands.gate`)
- [ ] Deepgram, Pinecone and Box show "Working" on `/setup`
- [ ] The teacher's real answers recorded, with permission to publish
- [ ] Four demo samples published on `/demo-setup`
- [ ] 18 new clips recorded on a later day; `/eval` shows the result; README results updated
- [ ] Restore from Box tested on the Sprite, into a new folder
- [ ] Home page tried in a private window on a phone
- [ ] Owner approves pushing the code to the public repo
- [ ] CI is green on GitHub
- [ ] Video recorded and linked in the README
- [ ] Social post published by the owner, tagging @flydotio
- [ ] Form submitted by the owner
