# Submission pack

Nothing here has been posted or submitted. The owner does both.

## Form answer (two sentences)

> Oldhands is an apprentice's agent that listens to a machine for 10 seconds and plays back what their teacher said, in the teacher's real voice, the last time it made that sound. When it does not recognise a sound it refuses to guess, helps ask the teacher with a one-time link, and tests itself before using the new answer.

## Form fields

| Field | Answer |
|---|---|
| Agent name | Oldhands |
| Connectors | Deepgram. Add Pinecone or Box only if `/setup` shows them as "Working" |
| Public demo URL | https://oldhands-caq7z.sprites.app |
| Android app | https://github.com/Aaditya1273/Oldhands/releases/latest/download/oldhands.apk |
| Public GitHub repo | https://github.com/Aaditya1273/Oldhands |
| Fly account email | Fill in only if it differs from the contact email |
| Social post link | Paste after posting |
| Notes for judges | "Start on the home page. No login or microphone is needed. In the video a second phone plays the machine noises." Add a line about accuracy only after `/eval` shows a result |

Official close: Jan 1, 11:59 PM Pacific, which is Jan 2, 1:29 PM IST. Our own deadline: evening of Dec 31 IST.

## Social post (draft)

> A machine makes a noise you don't know, and the person who would know isn't there.
> I built Oldhands for Hack-mas: it listens for 10 seconds and plays what your teacher said the last time it made that noise, in their own voice. If it doesn't know, it says so.
> Runs on one @flydotio Sprite, with Deepgram through a Sprites connector.
> https://oldhands-caq7z.sprites.app

Add Pinecone or Box only after `/setup` shows them as "Working".

## Video (75 seconds, two phones)

Phone 1 runs Oldhands. Phone 2 plays the machine noises. **Say this in the video**, so nobody thinks a real machine is in the room.

**Before filming**

1. Choose two noises from different kinds of machine, for example a drill and a washing machine. Use steady noises of at least 15 seconds that you recorded or are allowed to use. Two machines of the same kind can sound alike.
2. On phone 2, set the volume to about 70% and put it 20 cm from phone 1. Keep the room quiet.
3. On phone 1, open **Ask**, add a machine called "Workshop", then open **Teach**.
4. Teach noise A: 4 recordings. Restart the noise at a different point and move the phone a little each time. Then record the teacher's answer, check the words and press **Save and test**.
5. Try it once: noise A should play the voice, and noise B should say "No match recorded". If noise A is missed, use another noise. Do not film a result the app did not give.

**Filming**

| Time | Picture | Words |
|---|---|---|
| 0–8 s | Phone 2 plays noise A | "I'm alone, and a machine makes a noise I don't know. Here a second phone plays the machine." |
| 8–18 s | Phone 1: tap record, the ring moves (cut the wait short) | "Oldhands listens for ten seconds." |
| 18–32 s | The teacher's voice plays. Say nothing | *(the teacher's real voice)* |
| 32–44 s | Phone 2 plays noise B. "No match recorded" | "A different noise. It doesn't know this one, so it never guesses." |
| 44–58 s | Press "Ask my teacher", send the link, the teacher answers | "I send a link. My teacher listens and answers once. No app, no login." |
| 58–68 s | Play noise B again. The new answer plays | "Next time, it knows." |
| 68–75 s | The home page and its address | "One Fly.io Sprite. It sleeps when I don't need it." |

Noise B needs 3 more recordings before the link can be made, and the owner checks the words before the last shot. Do both off camera, and say so if anyone asks.

## Checklist

- [ ] Sound check passed on 23 real recordings (`python -m oldhands.gate`)
- [x] Deepgram is connected and has written down real answers
- [ ] Optional: Pinecone and Box show "Working" on `/setup`
- [ ] The teacher's real answers recorded, with permission to publish
- [ ] Four demo samples published on `/demo-setup`
- [ ] 18 new clips recorded on a later day; `/eval` shows the result; README results updated
- [ ] Only if Box is connected: restore from Box tested on the Sprite, into a new folder
- [ ] Home page tried in a private window on a phone
- [x] The code is in the public repo
- [ ] CI is green on GitHub for the last change
- [ ] If a second phone played the sound check noises, the README and `/eval` say so
- [ ] Video recorded and linked in the README
- [ ] Social post published by the owner, tagging @flydotio
- [ ] Form submitted by the owner
