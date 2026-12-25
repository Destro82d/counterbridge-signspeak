> **Superseded for filming (2026-12-25): follow DEMO_FILMING_PACK.md.**
> This outline's shot timings, clip choice and narration predate the
> dry-run audit; where they differ, the filming pack wins.

# CounterBridge demo video script (≤3 min, YouTube/Vimeo public or unlisted)

Rules check: ≤3 minutes, showing it working, no third-party copyrighted
material without permission, English or ASL fine, captions optional (we
caption anyway — accessibility is the product). **Never fake signing.**

Sponsor guidance (Ryan Hait-Campbell, Product & Growth Lead, email reply
2026-12-18): Sign-Speak cannot provide sample videos to hackathon
participants; official sample clips are not required and using none does
not affect the entry. Film a consenting signer, or use our own fictional
or dummy data. **Primary demo path is therefore labelled dummy data**
(Shot 3A); a consenting genuine signer (Shot 3B) is an upgrade only if
one is found in time. The documentation sample-sentences folder is not
cleared for demo reuse — do not use it.

## Shot list (target 2:30, hard cap 3:00)

**0:00–0:15 — The problem (hook)**
Visual: café counter, two people, a notepad being passed back and forth.
Voiceover/caption: "A Deaf customer. Hearing staff. Today, this is the
technology: a notepad. Staff can't reply in sign at all. CounterBridge
closes both directions."

**0:15–0:30 — One screen**
Visual: CounterBridge kiosk UI, both panels. Cursor traces customer panel
→ staff panel → conversation thread.
VO: "One screen. Customer signs on the left. Staff reply on the right.
Everything stays in the thread, captions always on."

**0:30–1:05 — Customer direction (labelled dummy data, primary path)**
Visual: upload our own fictional test clip — the avatar-generated signed
sentence from our integration test — through the customer upload path.
On-screen label burned in for the whole shot: "Dummy data: avatar-signed
test clip, not a human signer." Show text landing large on screen with
timed segments, confidence guidance, and spoken audio for staff (audible
in video). Downloadable SRT shown in one click.
VO: "Sign-Speak confirmed sample clips aren't required, so this is our
own dummy data — an avatar-signed test clip, labelled as such, never
presented as a human signer. Staff read it, hear it, and the captions
are timed — nothing is audio-only."
- Shot 3B upgrade if a consenting genuine signer is found: signer signs
  a counter sentence to camera (e.g. ordering / asking where something
  is), recording shown, same text/captions/audio landing. Credit the
  signer on screen with consent basis stated. Swap 3B in for 3A only
  with consent secured; otherwise 3A stands and the entry is unaffected
  per sponsor guidance above.

**1:05–1:40 — Staff reply, signed back**
Visual: staff taps quick phrase "Your order will be ready in five
minutes", presses "Sign my reply". Avatar signs it; WebVTT captions +
synced caption line visible; then a typed custom reply for contrast.
VO: "Staff don't need to know sign. Quick phrases for what counters
actually say, or type anything — the avatar signs it back, captioned."

**1:40–2:05 — Accessibility + thread**
Visual: large-text toggle, keyboard-only navigation flash, full
conversation thread with timestamps, mobile stacked layout.
VO: "Large text, full keyboard control, high contrast, works on a phone.
The whole conversation stays visible — either side can re-read it."

**2:05–2:25 — Engineering honesty**
Visual: health endpoint / credit guard banner / mock-mode label, one
second each.
VO: "Built on the Sign-Speak /v1 API with credit guards so a public demo
can't drain the account, and an honestly labelled mock mode — we never
present fake signing as real."

**2:25–2:40 — Close**
Visual: both panels, thread complete, footer disclaimer readable.
VO: "CounterBridge is a bridge for everyday counter talk — not a
replacement for a qualified interpreter. But for the coffee, the
pharmacy, the ticket window: both directions, finally."

## Production notes

- Record screen at 1080p, captions burned in + uploaded SRT to YouTube.
- Rehearse UI flow in `DEMO_MODE=mock` (zero credit); film live takes
  once, deliberately — each full exchange burns a fraction of a credit
  (measured: generation 0.065, recognition 0.021, speech ~0.006).
- Keep total runtime ≤2:45 to leave margin under the 3:00 cap.
- Title: "CounterBridge — two-way ASL service-counter bridge (Sign-Speak IRIS 5)".
- Description: one-line pitch + live demo link + repo link + dummy-data
  disclosure ("customer-direction clip is our own avatar-signed test
  data, per sponsor guidance 2026-12-18; no official sample clips
  used"), or signer credit + consent basis if Shot 3B is used.

## Ready assets + filming checklist (updated 2026-12-23)

- Live site: https://counterbridge-signspeak-production.up.railway.app/ — first screen now has the 10-second judge path;
  open the video on it so judges see exactly what they will click.
- Labelled dummy clip saved at `demo-assets/dummy-avatar-clip.mp4`
  (9.4 MB, our own avatar generation "Hello, welcome. How can I help you
  today?", downloaded from our live deployment 23 Dec). Upload THIS file
  in Shot 3A; burn in the dummy-data label for the whole shot.
- Before filming: fresh browser profile, large-text OFF for shot 1,
  clear conversation, check /api/health shows live mode, rehearse once
  in mock, then one live take. Keep a second take of the staff-reply
  shot as insurance against a slow generation.
- If live generation stalls on camera: keep recording, narrate the
  elapsed-seconds busy state (it is a feature), cut dead time in edit;
  never splice in a mock result as if live.
- Export 1080p, burned captions + SRT upload, runtime <=2:45, unlisted
  link tested in a private window before pasting into the form.
- Submit 28 Dec (not 30th); entry is final, no edits.
