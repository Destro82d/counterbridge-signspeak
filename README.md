# CounterBridge 🤟

**A two-way service-counter bridge for Deaf ASL customers and hearing staff.**
The customer signs to a camera; CounterBridge turns it into on-screen text
*and* spoken audio for staff. Staff type a short reply; a signing avatar
signs it back on screen, with captions always visible. The whole exchange
stays on screen as a conversation thread — nothing is ever audio-only.

**Live demo:** https://counterbridge-signspeak-production.up.railway.app/  
**Repo:** https://github.com/Destro82d/counterbridge-signspeak

Built for the **Sign-Speak IRIS hackathon** (submit by 28 Dec, closes
1 Jan 10:29 IST) on the Sign-Speak `/v1` API. Python 3.12 **standard
library only** — no pip installs, no build step, no external assets. One
server file, three static files.

> CounterBridge is a demo bridge, not a replacement for a qualified ASL
> interpreter. For medical, legal, or emergency conversations, get an
> interpreter. That line is in the app footer too — honesty is a feature.

## Judge quickstart (2 minutes)

**Mock run — no API key, no credit, works offline after clone:**

```bash
cd signspeak
DEMO_MODE=mock python3 server.py
# open http://127.0.0.1:8080
```

**What to click:**

1. **Staff replies (right panel):** tap a quick phrase (e.g. under
   *Order & wait*), then press **Sign my reply**. In mock mode you get an
   honestly-labelled placeholder plus timed captions — never fake signing.
2. **Customer signs (left panel):** upload any short MP4/WebM clip (or
   start the camera on localhost/HTTPS, record, stop), then press
   **Translate my signing**. Mock mode returns a `[MOCK]`-tagged result
   with captions, an SRT download, and a tone instead of fake speech.
3. Toggle **Large text** (top right); watch both turns land in the
   **Conversation** thread below. Everything is keyboard-operable.
4. Sanity check: `curl http://127.0.0.1:8080/api/health` — reports
   mode, rate limits, and daily-cap usage. It never calls the upstream
   API, so health checks spend zero credit.

**Live run — real Sign-Speak calls, real credit:**

```bash
SIGN_SPEAK_API_KEY=<your key> python3 server.py   # hosted / any machine
python3 server.py                                  # this team's Muse VM only
# open http://127.0.0.1:8080  (camera needs localhost or HTTPS)
```

Live mode is credit-guarded before the first call: per-IP hourly limits
(12 translations / 12 generations / 30 speech), a persisted global cap
of 100 translation+generation jobs and 200 speech calls per UTC day,
and one JSONL line per real API call in `logs/api_calls.jsonl`. If
credit runs out, the UI shows a "Demo credit exhausted" banner with a
fallback instruction instead of an error page. Tests:
`python3 -m unittest discover -s tests -v` (30 tests, mock, zero calls).

## Why this problem

A Deaf customer at a café, pharmacy, or ticket counter today gets a
notepad, a phone typed back and forth, or a shrug. Staff have no way to
reply in sign. CounterBridge closes **both** directions on one kiosk
screen: sign → text + speech for staff, typed text → signing avatar +
captions for the customer, with quick phrases for the replies counters
actually give ("Your order will be ready in five minutes", "Please show
your receipt").

## Architecture

```
Customer panel                     server.py (stdlib http.server)        Sign-Speak /v1
──────────────                     ──────────────────────────────        ──────────────
camera (getUserMedia /             POST /api/translate
 MediaRecorder) or upload    ──▶     validate (25 MB cap, mime allowlist,
 video (base64 JSON)                 magic-byte sniff)                  POST /sign/translations
                                     ≤8 MB: inline base64      ──▶       model iris.5.glance,
                                     >8 MB: POST /files (purpose=input)  response_format srt
                                            + file_id, wait ready       poll GET …/{id} (backoff)
                                     SRT captions (API file, or
                                      generated from segments)
                                     POST /audio/speech (tts.1)  ──▶    audio/mpeg
                               ◀──   text + segments + confidence
                                     + SRT + /api/audio/<id>

Staff panel
───────────
typed reply (≤500 chars)     ──▶   POST /api/reply
or quick-phrase button               POST /sign/generations     ──▶     model slg.3.md,
                                     poll GET …/{id}                     avatar v2-subject-1…
                                     download presigned video
                                      server-side → local cache
                                      (demo survives URL expiry)
                                     WebVTT built from segments
                               ◀──   /api/video/<id> (Range support)
                                     + /api/captions/<id>.vtt

Both directions ──▶ data/history.json (timestamped, clearable)
Every real API call ──▶ logs/api_calls.jsonl (ts, endpoint, status, usage)
```

Key engineering choices:

- **The API key never reaches the browser.** Locally it is injected
  server-side via the Muse surrogate credential helper
  (`custom.sign-speak-v1`, host-pinned to `api.sign-speak.com`, redirects
  disabled on authenticated requests). On a hosted server, set
  `SIGN_SPEAK_API_KEY` in the environment instead — judges' infrastructure
  has no Muse surrogate. The key is never logged.
- **Presigned URLs expire; demos must not.** Avatar videos and caption
  files are downloaded server-side (https only, size-capped, no auth
  header) into `cache/` and served locally with HTTP Range support.
- **Prevention before spend.** Uploads are size-capped (25 MB), mime
  allowlisted, and magic-byte sniffed before any credit is touched.
  Per-IP rate limits (default 12 translations + 12 generations + 30
  speech per hour — sized for judges sharing one NAT IP) and persisted
  global daily caps (100 jobs + 200 speech calls per UTC day) bound
  worst-case credit burn even if the demo link is shared publicly. A
  concurrency slot (8 jobs) rejects floods with a friendly "busy"
  message *before* any counter is consumed.
- **Graceful failure.** API errors map to friendly states: `402` →
  "Demo credit exhausted" banner with a fallback instruction for staff;
  `429` → retry-after; auth/config errors never leak upstream detail.
  If TTS fails, the translation text still lands — speech is best-effort,
  text is the record.
- **Mock mode is honest.** `DEMO_MODE=mock` returns canned, clearly
  labelled responses with **zero** API calls: a tone instead of fake
  speech, a placeholder instead of fake signing. The UI shows a mock
  banner and tags history entries `MOCK`.

## Run it

```bash
cd ~/workspace/signspeak

# UI testing / rehearsal — no API calls, no credit spent
DEMO_MODE=mock python3 server.py
# → http://127.0.0.1:8080

# Live (local Muse VM: surrogate credential; hosted: env key)
python3 server.py
SIGN_SPEAK_API_KEY=... HOST=0.0.0.0 PORT=8080 python3 server.py
```

Camera capture needs a **secure context**: `localhost` works; any hosted
deployment must be HTTPS or `getUserMedia` will refuse. Upload works
anywhere.

### Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `DEMO_MODE` | _(live)_ | `mock` = canned responses, zero API calls, labelled in UI |
| `SIGN_SPEAK_API_KEY` | _(unset)_ | Bearer key for hosted deployment; unset = Muse surrogate |
| `HOST` / `PORT` | `127.0.0.1` / `8080` | Bind address (set `HOST=0.0.0.0` behind a host/proxy) |
| `RATE_TRANSLATIONS_PER_HOUR` | `12` | Per-IP translation limit |
| `RATE_GENERATIONS_PER_HOUR` | `12` | Per-IP avatar-generation limit |
| `RATE_SPEECH_PER_HOUR` | `30` | Per-IP TTS limit |
| `GLOBAL_DAILY_JOB_CAP` | `100` | Translation+generation jobs per UTC day, persisted across restarts (mock mode exempt — no credit at stake) |
| `GLOBAL_DAILY_SPEECH_CAP` | `200` | TTS calls per UTC day (incl. the direct `/api/speech` endpoint), persisted, mock exempt |
| `TRANSLATION_TIMEOUT_SEC` | `180` | Poll deadline for translation jobs |
| `GENERATION_TIMEOUT_SEC` | `300` | Poll deadline for generation jobs |
| `SIGN_SPEAK_FILE_PURPOSE` | `input` | `/files` purpose (enum verified in OpenAPI: `input` \| `fine_tune`) |
| `COUNTERBRIDGE_HOME` | app dir | Where `data/`, `logs/`, `cache/` live (point at a writable volume when hosted) |
| `TRUST_PROXY_HEADERS` | _(off)_ | `1` = rate-limit by `X-Forwarded-For` (only behind a proxy you control) |

## Credit discipline

- Every real API call appends one line to `logs/api_calls.jsonl`:
  timestamp, endpoint, HTTP status, `usage.input_seconds` when reported.
  Audit spend with `wc -l logs/api_calls.jsonl` / `jq`.
- Rehearse in mock mode. Live-test each direction **once** end-to-end,
  then stop — the log proves what was spent.
- Rate limits + daily cap are set *before* the demo link is shared, not
  after a surprise bill. A `402` degrades to a clear banner, not a crash.

## Accessibility notes

- **Captions always visible, never audio-only:** customer text is large
  on screen with timed segments + downloadable SRT; avatar video carries
  a WebVTT `<track>` *and* a caption line under the video synced to
  playback, plus the full timed transcript.
- `aria-live` polite status region; visible errors use `role="alert"`
  (announced once, never double-announced); every control is a native
  button/input/select (full keyboard operation, incl. Enter /
  Ctrl+Enter shortcuts and focus restored after busy states), visible
  `:focus-visible` outlines (6.1:1), skip link to a focusable main,
  labelled landmarks and phrase groups.
- High-contrast palette (body text ≥10:1, primary buttons ≥6.6:1),
  large-text toggle that persists across reloads, 48px touch targets,
  mirrored camera preview (recording stays unmirrored for the
  translator), `prefers-reduced-motion` respected, works stacked on
  mobile. Slow jobs show elapsed seconds instead of looking hung.
- Confidence is shown with plain guidance ("If it looks wrong, sign
  again more slowly") instead of a naked number.
- Known limits: avatar signing quality is the model's, not ours; ASL
  regional variation and fingerspelling accuracy are unproven until
  tested with real signing (see below). We claim a bridge, not fluency.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

30 tests, stdlib only, mock mode, zero API calls: rate-limiter window
behaviour, daily-cap persistence/corruption/peek, VTT/SRT generation and
escaping, segment/confidence normalization, error mapping
(402/429/auth/5xx, no upstream leak incl. failed-job messages),
magic-byte sniffing, presigned-URL guard, speech daily cap and busy-slot
rejection (neither burns allowance), cache pruning, and full mock
endpoints on an in-process server (translate → audio → history; reply →
captions with `video_url: null`; validation/type-guard rejections;
data-URL base64; media path-traversal blocked; Range requests;
rate-limit integration; HEAD/405 JSON; health shape; static
accessibility markers).

## Judging-criteria mapping

| Criterion | Weight | Where CounterBridge earns it |
|---|---|---|
| Deaf-community impact | 30% | Real counter scenario, **both** directions closed; quick phrases from actual counter speech; conversation thread persists; honest interpreter disclaimer instead of overclaiming |
| Technical | 25% | Full async job lifecycle (create → poll with backoff → timeout), `/files` path for large video, presigned-URL proxy-cache with Range serving, SRT/VTT generation, rate limiting + daily cap, error taxonomy, mock mode, 30 automated tests, stdlib-only (runs anywhere) |
| Innovation | 20% | Two-way kiosk framing rather than one-way translator; staff-side quick phrases; credit-exhausted state designed as a first-class UX, not an error page; honest-mock design |
| Accessibility / UX | 15% | Captions never optional, aria-live, keyboard-complete, large-text, high contrast, mobile layout, confidence in plain language |
| Demo | 10% | One screen tells the whole story; mock mode rehearses the UI for free; cached media means the live demo can't die on an expired URL |

## What remains before submission

1. **Live tests (few, deliberate):** done once each on 2026-12-17 —
   `logs/api_calls.jsonl` shows a completed generation, a `/files`
   upload reaching ready, a completed translation, and a speech call.
   Still unproven: WebM-from-MediaRecorder acceptance (MP4 is preferred
   when the browser supports recording it) and, above all, translation
   quality on genuine ASL (next item). Keep watching the log; rehearse
   in mock mode.
2. **Genuine ASL demo input — never fake signing.** The demo needs a real
   signer: a Deaf signer, an ASL-fluent volunteer, or a licensed/public
   ASL clip used with permission and credited. Do **not** mime, use
   generated signing as "input", or present mock output as real. If no
   genuine signer is available, say so in the submission and demo the
   staff→avatar direction live plus the customer direction with a
   credited public clip.
3. **Hosting choice:** any host that runs Python 3.12 with HTTPS (camera
   requirement) and a writable volume for `COUNTERBRIDGE_HOME`; set
   `SIGN_SPEAK_API_KEY`, `HOST=0.0.0.0`, tight rate limits, and a daily
   cap sized to the demo credit. Verify the host doesn't sleep mid-demo.
4. **Demo video script outline (≤2 min):** (0:00) the problem — Deaf
   customer, hearing staff, notepad; (0:15) customer signs a coffee
   order → text + speech; (0:45) staff taps a quick phrase → avatar
   signs it with captions; (1:15) conversation thread + large-text
   toggle; (1:35) honesty close — bridge, not interpreter replacement;
   mock/credit states mentioned in one line.
5. **Submission form fields to verify on the hackathon page** (do not
   assume): exact deadline/timezone, demo-video length/hosting rules,
   whether a live hosted URL is required or optional, team-size and
   eligibility rules, required fields (repo link? write-up length?
   Deaf-community involvement statement?), and whether API credit is
   topped up for finalists. Check each against the page before submit.
6. **Submit by 28 Dec** (closes 1 Jan 10:29 IST) — a day early, after a
   fresh-clone run: `DEMO_MODE=mock python3 server.py` + tests green.

## Layout

```
server.py            # everything server-side (stdlib only)
static/index.html    # kiosk UI structure
static/styles.css    # high-contrast two-column layout
static/app.js        # camera, upload, panels, history (vanilla JS)
tests/               # unittest suite (mock mode)
data/  logs/  cache/ # runtime: history, API call log, cached media
smoke/hello.mp3      # earlier verified TTS smoke test (kept)
```
