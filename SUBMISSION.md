# CounterBridge — Sign-Speak IRIS 5 submission pack (DRAFT)

Verified against sign-speak.com/hackathon + /hackathon/rules on 2026-12-17;
form fields/limits re-verified on the live public form 2026-12-24 (no login
needed to view fields; no prefilled link prefix visible in page text —
re-check for a prefilled `https://` in the actual inputs at submit time).
**Entry is final once submitted — no edits, no resubmission.** Submit target
28 Dec (moved up to clear the Slapjam window); hard deadline 31 Dec 2026 11:59 PM ET = 1 Jan 2027 10:29 IST.
Prototype must stay free/working for judges through 5 Jan 2027. Demo video
≤3 min, public/unlisted YouTube or Vimeo. Character limits (live form, 2026-12-24): Short description is ONE field,
hint "What is it, in a sentence or two? What problem does it solve, and who
is it for?", 1000 max. Which parts are new / integration / technical
verification also 1000 max each. Working prototype, demo video, code
repository and the three product-feedback prompts show no character limit.

## Form fields, in page order

1. **Your name:** [USER: real legal name, as registered]
2. **Email:** [USER: registered email — winner affidavit clock is 1 business day from ~5 Jan email]
3. **Team name:** (blank — solo)
4. **Collaborators:** (blank — solo)
5. **Project name:** CounterBridge

6. **Short description** (ONE field, 1000 max — paste pitch + description
   together as one value; combined length 896 chars)
   One-line pitch (first sentence of the paste value):
   > CounterBridge lets a Deaf customer sign to a counter kiosk and get a signed reply back — both directions, one screen, captions always on.

   Description (continues the same paste value after one space):
   > A Deaf customer at a café, pharmacy, or ticket counter today gets a notepad, a phone typed back and forth, or a shrug — and staff have no way to reply in sign. CounterBridge closes both directions on one kiosk screen. The customer signs to the camera (or uploads a clip); staff see the English text with timed captions and hear it spoken. Staff type a reply or tap a quick phrase counters actually use ("Your order will be ready in five minutes"); a signing avatar signs it back with captions and a synced transcript. The whole exchange stays on screen as a conversation thread — nothing is ever audio-only. It is a bridge for everyday counter talk, honestly labelled as not a replacement for a qualified interpreter in medical, legal, or emergency settings.

7. **Which parts are new?** (1000 max; paste value 794 chars)
   > Everything is new, built during the hackathon period: the two-way kiosk UI (camera capture/upload, staff panel, quick phrases, session-private conversation thread), the Python standard-library server (async job polling with backoff, large-file upload path, presigned-media proxy-cache so demo links survive URL expiry, SRT/WebVTT caption generation), credit guards (per-IP rate limits, persisted daily caps, upload validation before any credit is spent), graceful error states including a designed credit-exhausted fallback, an honestly labelled zero-credit mock mode for rehearsal, accessibility work (aria-live, keyboard-complete, large-text, high contrast), and 33 automated tests. Sign-Speak's API provides recognition, avatar generation, and speech; all application code around it is ours.

8. **Working prototype** (paste value is the URL alone, so a URL-validated
   input cannot reject it):
   > https://counterbridge-signspeak-production.up.railway.app/
   Note (not pasted): live on Railway since 23 Dec 2026, health-verified,
   one real generation proven; must work through 5 Jan. Judge path on
   first screen: 'Try it in 10 seconds' (tap phrase -> Sign my reply, no
   camera needed; customer direction: Use labelled test clip ->
   Translate my signing, no ASL/clip of their own needed). If the input
   accepts free text, appending that judge
   path sentence is safe — decide from the actual input at submit time.

9. **Demo video:** [USER: YouTube/Vimeo public-or-unlisted link, ≤3 min — script in DEMO_SCRIPT.md. Sponsor guidance (Ryan Hait-Campbell, Product & Growth Lead, 2026-12-18): Sign-Speak cannot provide sample videos to participants; official sample clips are not required and entry is unaffected. Primary path: own fictional/dummy data — labelled avatar-roundtrip clip, honestly labelled on screen, never presented as a human signer. Consenting genuine signer only as upgrade if found. Do not use documentation sample-sentences folder.]

10. **How is Sign-Speak's technology integrated?** (1000 max, hint asks which endpoints/SDK and where IRIS 5 fits; paste value 703 chars)
    > CounterBridge uses the Sign-Speak /v1 REST API server-side; the key never reaches the browser. Customer signing video goes to POST /sign/translations (iris.5.glance, SRT response format; inline base64 for small clips, POST /files for larger ones), polled to completion with backoff; segments, confidence, and captions render on screen and POST /audio/speech (tts.1) speaks the text for staff. Staff replies go to POST /sign/generations (slg.3.md avatar), polled, then the presigned avatar video is downloaded server-side into a local cache and served with WebVTT captions built from the returned segments. Every API call is logged with usage; rate limits and daily caps bound credit burn during judging.

11. **Technical verification** (1000 max; paste value 596 chars; public-repo route)
    > Public repository: https://github.com/Destro82d/counterbridge-signspeak — Python 3.12 standard library only — no installs. Judge quickstart in the README: DEMO_MODE=mock python3 server.py runs the full UI with zero API calls (mock responses clearly labelled, never presented as real signing); with SIGN_SPEAK_API_KEY set it runs live. 33 automated tests (python3 -m unittest discover -s tests) cover rate limiting, credit caps, caption generation, error mapping, upload validation, and full mock endpoints. API usage records will show translations, generations, and speech calls matching the demo.

12. **Code repository link (optional):** https://github.com/Destro82d/counterbridge-signspeak

13. **Product feedback** (three prompts, labels as on live form 2026-12-24, no limit shown; mandatory-ness unverified — answer all)
    - *How easy was the Sign-Speak API to use?* (350 chars) > The /v1 API was straightforward once on the right docs: async jobs with polling, clear segment/confidence output, and usage reporting made credit discipline easy to verify. The one trap: legacy and /v1 docs accept different keys, and a /v1 key on legacy endpoints fails as "invalid API key" — a portal signpost would save every new developer an hour.
    - *What worked well?* (296 chars) > Recognition returned timed segments plus SRT in one call, avatar generation segments made synced captions trivial, and per-call usage numbers let us measure burn precisely (a full two-way exchange cost a fraction of one credit). Presigned media URLs plus server-side caching made the demo robust.
    - *What should we improve?* (406 chars) > Publish per-request credit pricing next to each endpoint so builders can budget before integrating; document MediaRecorder/WebM acceptance explicitly for browser camera capture; and state demo-input guidance in the hackathon rules themselves — we asked, and the team helpfully confirmed dummy data is welcome and sample clips are not required, but entrants shouldn't need an email round-trip to learn that.

## Hosting note (LIVE since 2026-12-23)

- **Live:** https://counterbridge-signspeak-production.up.railway.app/ (Railway, GitHub-login trial, no card). Repo: https://github.com/Destro82d/counterbridge-signspeak. requirements.txt + .python-version markers added 23 Dec for rebuild safety. Fallback if Railway fails before 5 Jan: Render Free per original note below.

## Original hosting research (2026-12-17)

- **Primary: Railway** — no card, HTTPS subdomain, long-running Python,
  persistent volume, and the 30-day trial does not sleep. Sign up
  **22–27 Dec** so the trial covers judging (1–5 Jan) with margin; sign in
  with GitHub for Full Trial outbound access; test one real API call day
  one; never add a card. Expected cost well under the $5 trial credit.
- **Fallback: Render Free** — no card, HTTPS, real Python server; sleeps
  after 15 idle minutes (~1 min wake), ephemeral filesystem (history/cache
  lost on spin-down — acceptable, not ideal).
- **Fly.io cannot host this** through 5 Jan without a card: machines stop
  after 5 minutes continuous runtime on the $1 credit, and the credit
  expires ~7 days after creation. Card path auto-bills whole month if
  $5 exceeded — violates the $0/no-card rule.
- Card blockers: Google Cloud Run, Oracle Always Free, Koyeb, Hugging Face
  Docker Spaces (paid), Replit (paid for new users).

## Pre-submit checklist (entry is final)

- [x] Live URL deployed + health/generation verified 23 Dec; retest from a fresh browser before submit: loads HTTPS, camera prompt works, one real translation + one real generation succeed, credit guards sane
- [ ] Demo video link public/unlisted, ≤3 min, captions checked, dummy-data label burned in (or signer consent documented), no official sample clips, no unconsented footage
- [x] Repo public (https://github.com/Destro82d/counterbridge-signspeak), secret-scanned; fresh clone downloaded 24 Dec (c33a305, 1.1s) but running clone code was blocked by a security check that day — quickstart re-verified statically + local test suite; re-run mock quickstart from a fresh clone before submit if possible, no key anywhere in repo/history
- [ ] All ≤1000-char fields pasted exactly; name/email match registration
- [ ] Submit 28 Dec; screenshot confirmation; keep prototype up through 5 Jan; watch email daily 4–7 Jan (affidavit 1 business day)
