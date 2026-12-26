# CounterBridge demo filming pack — one short session (target ≤2:45, cap 3:00)

Canonical filming document (dry-run audited against the live UI
2026-12-25; DEMO_SCRIPT.md is the older outline — follow THIS pack).
User session = screen-record + read the NARRATION lines below (or
captions only, no voice — captions are burned in either way). Upload
unlisted to YouTube, test link in a private window, paste link into
SUBMISSION.md field 9. Submit 28 Dec; entry is final.

Every UI label below is quoted exactly as it appears on the live page
(backticks) and locked by an automated test, so the clicks cannot
silently drift from the screen again.

## Before record (2 min)
- [ ] Open an incognito/private window (a fresh normal window keeps
      the saved large-text setting and session) and go to
      https://counterbridge-signspeak-production.up.railway.app/
- [ ] First screen shows `Try it in 10 seconds — no camera needed`.
      If the text looks oversized, click `Large text` (top-right)
      once to turn it off. Scroll to the `Conversation` heading; if
      old entries show, click `Clear conversation`. Scroll back to
      the top.
- [ ] The customer panel now also shows a `Use labelled test clip`
      button (judge path, added 26 Dec) — ignore it while filming;
      shot 2 still uploads the file below exactly as rehearsed.
- [ ] Have ready to upload: demo-assets/customer-medicine-labelled.mp4
      ("I need my medicine, please." — cleanest read-back, pharmacy
      framing; expected read-back "I need my medication, please.")
- [ ] Screen record 1080p, mic on if narrating. Rehearse the clicks
      WITHOUT recording and do not press `Translate my signing` or
      `Sign my reply` in rehearsal — those two buttons are the live,
      credit-spending calls. One live take after rehearsal.
      Each live exchange burns a fraction of a credit (~0.09 total).
- [ ] If generation stalls: keep recording, narrate the
      elapsed-seconds busy state, cut dead time in edit. Never splice
      a mock result in as if live.

## Shot-by-shot (clicks + exact narration)
Pause narration during waits; resume when the result lands. The SRT
is a starting grid timed to these shots — shift cues to the final
cut in the editor.

1. 0:00–0:15 Live site first screen, cursor on the 10-second strip.
   NARRATION: A Deaf customer. Hearing staff. Today the technology is a notepad, and staff can't reply in sign at all. CounterBridge closes both directions on one screen.
2. 0:15–0:55 Customer panel: click `Upload video` → choose
   customer-medicine-labelled.mp4 → press play on the clip preview
   for a few seconds (it does not autoplay; this is where the burned-in
   label "Dummy data: avatar-signed test clip, not a human signer."
   is readable), pause it → tap the `💊 Pharmacy` hint chip → click
   `Translate my signing`. When the text lands under `Customer said`,
   click `✓ That's right` (only if the meaning is right — if it is
   wrong, click `✗ Not right — sign again` and retake; never confirm
   a wrong translation on camera). If the spoken audio didn't
   autoplay, press play on the audio player. Then open
   `Captions (timed text)`.
   NARRATION: Sign-Speak confirmed sample clips aren't required, so this is our own labelled dummy data — never presented as a human signer. Staff read it, hear it, and the customer confirms the text before anyone acts on it. Nothing is audio-only.
3. 0:55–1:35 Staff panel: tap the quick phrase
   `Please wait here. I will check for you.` (Greeting & help group —
   fits the pharmacy clip) → click `Sign my reply`. Avatar signs,
   captions under the video. Then type a reply that is NOT a quick
   phrase, `Your medicine is ready at the counter.` → `Sign my reply`
   again (cut the wait in edit). This second, typed reply is the
   first thing to cut if the take runs long.
   NARRATION: Staff don't need to know sign. Quick phrases for what counters actually say — wording we measured and tuned — or type anything. The avatar signs it back, captioned.
4. 1:35–2:00 Scroll back to the top, click `Large text` ON, scroll
   down to the `Conversation` heading, show both turns in order.
   Leave large text on for the footer shot.
   NARRATION: Large text, full keyboard control, high contrast. The whole conversation stays visible, private to this browser session — either side can re-read it.
5. 2:00–2:20 Scroll to the footer disclaimer, zoom/read it. The
   footer itself covers the interpreter disclaimer and privacy; the
   credit-guard/mock sentence is spoken, not shown — do not claim
   it is on screen.
   NARRATION: Videos go to the Sign-Speak service for translation, and the thread can be cleared at any time. Credit guards and an honestly labelled mock mode protect the public demo — we never present fake signing as real.
6. 2:20–2:40 Scroll back to the top, click `Large text` OFF, show
   both panels.
   NARRATION: CounterBridge is a bridge for everyday counter talk — not a replacement for a qualified interpreter. But for the coffee, the pharmacy, the ticket window: both directions, finally.

Narration total is 183 words ≈ 1:25–1:35 spoken at a calm pace; the
rest of each shot is click and wait time, so the take lands ≤2:45.
If over, cut shot 3's typed reply first.

## Captions SRT (upload alongside; adjust timings to final cut)
See DEMO_CAPTIONS.srt in this folder — same narration, split into
sentence-level cues timed to the shot list above (no cue over
12 words, so each cue can be shifted to the final cut). Burn
captions in too if the editor allows one click.

## YouTube paste copy
Title:
CounterBridge — two-way ASL service-counter bridge (Sign-Speak IRIS 5)

Description:
CounterBridge lets a Deaf customer sign to a counter kiosk and get a signed reply back — both directions, one screen, captions always on.
Live demo: https://counterbridge-signspeak-production.up.railway.app/
Code: https://github.com/Destro82d/counterbridge-signspeak
Disclosure: the customer-direction clip is our own avatar-signed dummy test data, labelled on screen, per sponsor guidance 2026-12-18 (official sample clips are not provided/required). No official sample clips used. CounterBridge is a bridge for everyday counter talk, not a replacement for a qualified ASL interpreter.

## After upload
- [ ] Unlisted, link opens in private/incognito window, runtime ≤2:45 shown
- [ ] Captions visible (uploaded SRT selected, not only auto-captions);
      dummy-data label readable in shot 2; `✓ That's right` click visible
- [ ] Paste link into SUBMISSION.md field 9; tell Frank "video done" —
      Frank re-checks live site + repo, then 28 Dec submit walkthrough
