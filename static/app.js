"use strict";
/* CounterBridge frontend — vanilla JS, no build step, no external assets.
   Captions/text are always on screen; audio is never the only channel. */

const $ = (id) => document.getElementById(id);
const MAX_VIDEO_BYTES = 25 * 1024 * 1024;

let mediaStream = null;
let recorder = null;
let recordedChunks = [];
let currentClip = null; // {blob, mime}
let recordTimerId = null;
let recordStartedAt = 0;
/* Per-visitor session: conversation history is partitioned server-side by
   a hash of this id, so the public demo never mixes visitors' threads. */
const sessionId = (() => {
  try {
    let id = sessionStorage.getItem("counterbridge-session");
    if (!id) {
      id = (crypto.randomUUID ? crypto.randomUUID()
            : Math.random().toString(36).slice(2) + Date.now().toString(36));
      sessionStorage.setItem("counterbridge-session", id);
    }
    return id;
  } catch (e) { return "ephemeral-" + Math.random().toString(36).slice(2); }
})();

/* ---------- live regions / errors ---------- */
function announce(msg) { $("status-live").textContent = msg; }

function showError(el, err) {
  let msg = (err && err.message) || "Something went wrong. Please try again.";
  if (err && err.code === "credits_exhausted") {
    $("credit-banner").hidden = false;
  }
  if (err && err.retry_after) {
    const secs = Number(err.retry_after);
    msg += secs >= 120
      ? ` Try again in about ${Math.ceil(secs / 60)} minutes.`
      : ` Try again in about ${secs} seconds.`;
  }
  // The visible error has role="alert", so it is announced once;
  // writing the assertive live region too would double-announce.
  el.textContent = msg;
  el.hidden = false;
  el.scrollIntoView({ block: "nearest" });
}

async function apiPost(path, payload) {
  const controller = new AbortController();
  // Server worst case: 300s generation poll + 90s download. Stay above it
  // so the browser never aborts a job the server is still finishing.
  const timeout = setTimeout(() => controller.abort(), 8 * 60 * 1000);
  try {
    const resp = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json",
                   "X-CounterBridge-Session": sessionId },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const err = (data && data.error) || {};
      throw { code: err.code || "http_" + resp.status,
              message: err.message, retry_after: err.retry_after };
    }
    return data;
  } catch (e) {
    if (e && e.name === "AbortError") {
      throw { code: "timeout",
              message: "That took too long. Try a shorter clip." };
    }
    if (e && e.code) throw e;
    throw { code: "network",
            message: "Could not reach the kiosk server. Check the connection." };
  } finally {
    clearTimeout(timeout);
  }
}

const busyTimers = new Map();
function busy(btn, isBusy, busyText) {
  if (isBusy) {
    btn.dataset.label = btn.textContent;
    btn.dataset.hadFocus = String(document.activeElement === btn);
    btn.textContent = busyText;
    btn.disabled = true; // also blocks double-submit double-spend
    btn.setAttribute("aria-busy", "true");
    const started = Date.now();
    // Slow upstream must look alive, not hung: elapsed seconds on the
    // button, a polite spoken update every 20 seconds.
    busyTimers.set(btn, setInterval(() => {
      const secs = Math.floor((Date.now() - started) / 1000);
      btn.textContent = `${busyText} (${secs}s)`;
      if (secs > 0 && secs % 20 === 0) {
        announce(`Still working, ${secs} seconds so far. ` +
                 "Captions will appear here when ready.");
      }
    }, 1000));
  } else {
    clearInterval(busyTimers.get(btn));
    busyTimers.delete(btn);
    btn.textContent = btn.dataset.label || btn.textContent;
    btn.disabled = false;
    btn.removeAttribute("aria-busy");
    // Disabling the focused button drops focus to <body>; give it back.
    if (btn.dataset.hadFocus === "true" &&
        document.activeElement === document.body) btn.focus();
  }
}

/* ---------- large text ---------- */
function setLargeText(on, quiet) {
  document.documentElement.classList.toggle("large-text", on);
  $("large-text-btn").setAttribute("aria-pressed", String(on));
  try { localStorage.setItem("counterbridge-large-text", on ? "1" : "0"); }
  catch (e) { /* private mode: toggle still works for this session */ }
  if (!quiet) announce(on ? "Large text on." : "Large text off.");
}
$("large-text-btn").addEventListener("click", () => {
  setLargeText(!document.documentElement.classList.contains("large-text"));
});
try {
  if (localStorage.getItem("counterbridge-large-text") === "1") {
    setLargeText(true, true);
  }
} catch (e) { /* storage unavailable; default size stands */ }

/* ---------- camera / recording ---------- */
function pickRecorderMime() {
  const candidates = [
    "video/mp4;codecs=avc1",
    "video/mp4",
    "video/webm;codecs=vp9",
    "video/webm",
  ];
  if (!window.MediaRecorder) return null;
  return candidates.find((m) => MediaRecorder.isTypeSupported(m)) || "";
}

async function toggleCamera() {
  if (mediaStream) {
    stopCamera();
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    showError($("translate-error"), {
      message: "This browser cannot use the camera here (camera needs HTTPS " +
               "or localhost). Upload a video instead.",
    });
    return;
  }
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } },
      audio: false,
    });
  } catch (e) {
    showError($("translate-error"), {
      message: "Camera permission was not granted. Allow the camera, or " +
               "upload a video of signing instead.",
    });
    return;
  }
  const preview = $("camera-preview");
  preview.srcObject = mediaStream;
  preview.hidden = false;
  $("clip-preview").hidden = true;
  $("camera-placeholder").hidden = true;
  await preview.play().catch(() => {});
  $("camera-btn").textContent = "Turn camera off";
  $("record-btn").disabled = false;
  announce("Camera on. Press Record signing when ready.");
}

function stopCamera() {
  if (recorder && recorder.state !== "inactive") recorder.stop();
  if (mediaStream) mediaStream.getTracks().forEach((t) => t.stop());
  mediaStream = null;
  $("camera-preview").hidden = true;
  $("camera-preview").srcObject = null;
  if (!currentClip) $("camera-placeholder").hidden = false;
  $("camera-btn").textContent = "Start camera";
  $("record-btn").disabled = true;
  $("record-btn").setAttribute("aria-pressed", "false");
  announce("Camera off.");
}

let clipUrl = null;
function setClip(blob, mime) {
  currentClip = { blob, mime: (mime || blob.type || "video/mp4").split(";")[0] };
  const clip = $("clip-preview");
  if (clipUrl) URL.revokeObjectURL(clipUrl);
  clipUrl = URL.createObjectURL(blob);
  clip.src = clipUrl;
  clip.hidden = false;
  $("camera-preview").hidden = true;
  $("camera-placeholder").hidden = true;
  $("translate-btn").disabled = false;
  $("translate-ready").textContent = "Clip ready — press Translate my signing.";
  announce("Clip ready. Press Translate my signing.");
}

function toggleRecord() {
  if (recorder && recorder.state === "recording") {
    recorder.stop();
    return;
  }
  const mime = pickRecorderMime();
  if (mime === null) {
    showError($("translate-error"), {
      message: "Recording is not supported in this browser. Upload a video instead.",
    });
    return;
  }
  recordedChunks = [];
  recorder = new MediaRecorder(mediaStream,
    mime ? { mimeType: mime, videoBitsPerSecond: 2_500_000 } : undefined);
  recorder.ondataavailable = (e) => { if (e.data.size) recordedChunks.push(e.data); };
  recorder.onstop = () => {
    clearInterval(recordTimerId);
    $("record-timer").hidden = true;
    const btn = $("record-btn");
    btn.textContent = "● Record signing";
    btn.classList.remove("recording");
    btn.setAttribute("aria-pressed", "false");
    const type = recorder.mimeType || mime || "video/webm";
    setClip(new Blob(recordedChunks, { type }), type);
  };
  recorder.start(250);
  recordStartedAt = Date.now();
  const btn = $("record-btn");
  btn.textContent = "■ Stop recording";
  btn.classList.add("recording");
  btn.setAttribute("aria-pressed", "true");
  $("record-timer").hidden = false;
  $("translate-error").hidden = true;
  announce("Recording. Sign now, then press Stop recording.");
  recordTimerId = setInterval(() => {
    const s = Math.floor((Date.now() - recordStartedAt) / 1000);
    $("record-timer").textContent =
      `● ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    if (s >= 60) toggleRecord(); // one minute cap keeps clips translatable
  }, 250);
}

$("camera-btn").addEventListener("click", toggleCamera);
$("record-btn").addEventListener("click", toggleRecord);

$("upload-input").addEventListener("change", (e) => {
  const file = e.target.files[0];
  e.target.value = ""; // allow re-picking the same file after an error
  if (!file) return;
  if (file.size > MAX_VIDEO_BYTES) {
    showError($("translate-error"), {
      message: "That video is over 25 MB. Use a shorter clip (about a minute).",
    });
    return;
  }
  if (file.size === 0) {
    showError($("translate-error"), {
      message: "That file is empty. Choose a video of signing.",
    });
    return;
  }
  $("translate-error").hidden = true;
  // Some systems report no type for .mov/.m4v; infer from the extension.
  // The server still magic-byte-checks the actual bytes either way.
  const ext = (file.name.split(".").pop() || "").toLowerCase();
  const inferred = { mov: "video/quicktime", m4v: "video/x-m4v",
                     webm: "video/webm", mp4: "video/mp4" }[ext];
  setClip(file, file.type || inferred || "video/mp4");
});

/* Labelled dummy test clip: a judge with no camera and no ASL can still
   exercise sign -> text. Loading it spends nothing; only the explicit
   Translate press calls the API. The clip is our own avatar generation
   with the dummy-data label burned in — never a human signer. */
$("test-clip-btn").addEventListener("click", async () => {
  const btn = $("test-clip-btn");
  btn.disabled = true;
  try {
    const resp = await fetch("/test-clip.mp4");
    if (!resp.ok) throw new Error("test clip unavailable");
    const blob = await resp.blob();
    $("translate-error").hidden = true;
    setClip(blob, "video/mp4");
    $("hint-input").value = "pharmacy counter, medicine pickup";
    announce("Labelled test clip loaded. Press Translate my signing.");
    $("translate-btn").focus();
  } catch (e) {
    showError($("translate-error"), {
      message: "Could not load the test clip. Upload a video instead.",
    });
  } finally {
    btn.disabled = false;
  }
});

/* ---------- translate ---------- */
function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
    reader.onerror = reject;
    reader.readAsDataURL(blob);
  });
}

function renderSegments(listEl, segments) {
  listEl.innerHTML = "";
  (segments || []).forEach((seg) => {
    const li = document.createElement("li");
    const t = document.createElement("span");
    t.className = "t";
    t.textContent = `${Number(seg.start || 0).toFixed(1)}s–${Number(seg.end || 0).toFixed(1)}s `;
    li.append(t, document.createTextNode(seg.text || ""));
    listEl.appendChild(li);
  });
}

$("translate-btn").addEventListener("click", async () => {
  if (!currentClip) return;
  const btn = $("translate-btn");
  $("translate-error").hidden = true;
  busy(btn, true, "Translating signing…");
  announce("Translating your signing. This can take a few seconds.");
  try {
    const data = await apiPost("/api/translate", {
      video_base64: await blobToBase64(currentClip.blob),
      mime_type: currentClip.mime,
      hint: $("hint-input").value.trim(),
      voice: $("voice-select").value,
    });
    $("translate-result").hidden = false;
    $("translate-text").textContent = data.text;
    /* Measured 2026-12-23 roundtrip (10 counter phrases): reported
       confidence did NOT track correctness — a wrong translation scored
       93%, an exact one 51%. So never present it as a correctness score:
       show it plainly, always ask the customer to confirm, and flag only
       very low confidence as a reason to re-sign. */
    $("translate-confidence").textContent =
      data.confidence == null || !Number.isFinite(data.confidence)
        ? (data.mock ? "Mock result — no real translation happened."
                     : "Please check the text above is what was signed.")
        : data.confidence < 0.7
          ? `Low recognition confidence (${Math.round(data.confidence * 100)}%) — ` +
            "please confirm below, or sign again more slowly with hands and face in frame."
          : "Please confirm below that this is what was signed — " +
            "recognition can be wrong even when it sounds sure.";
    $("confirm-row").hidden = !!data.mock;
    $("confirm-note").textContent = "";
    const audio = $("translate-audio");
    if (data.audio_url) {
      audio.src = data.audio_url;
      audio.hidden = false;
      audio.play().catch(() => {}); // text stays primary if autoplay blocked
    } else {
      audio.removeAttribute("src");
      audio.hidden = true;
    }
    $("audio-note").textContent = data.audio_note || "";
    renderSegments($("translate-segments"), data.segments);
    const srtBlob = new Blob([data.srt || ""], { type: "text/plain" });
    const srtLink = $("srt-download");
    if (srtLink.dataset.url) URL.revokeObjectURL(srtLink.dataset.url);
    srtLink.dataset.url = URL.createObjectURL(srtBlob);
    srtLink.href = srtLink.dataset.url;
    $("translate-result").scrollIntoView({ block: "nearest" });
    announce(`Customer said: ${data.text}`);
    loadHistory();
  } catch (err) {
    showError($("translate-error"), err);
  } finally {
    busy(btn, false);
  }
});

/* ---------- staff reply ---------- */
$("reply-input").addEventListener("input", () => {
  $("reply-count").textContent = String($("reply-input").value.length);
});
/* Context hint chips: one tap sets the translator context. */
document.querySelectorAll(".hint-chip").forEach((btn) => {
  btn.addEventListener("click", () => {
    $("hint-input").value = btn.dataset.hint || "";
    announce(`Context set: ${btn.textContent.trim()}. Now translate your signing.`);
  });
});

/* Confirm-back recovery: the customer, not the confidence score, is the
   ground truth (measured 2026-12-23: confidence did not track errors). */
$("confirm-yes").addEventListener("click", () => {
  $("confirm-row").hidden = true;
  $("confirm-note").textContent = "✓ Confirmed by customer. Staff can reply below.";
  announce("Customer confirmed the translation.");
});
$("confirm-no").addEventListener("click", () => {
  $("confirm-row").hidden = true;
  $("confirm-note").textContent =
    "Not right — please sign again, slower, one request at a time. " +
    "Adding context above (coffee, pharmacy, payment) helps.";
  announce("Customer says that was not right. Please sign again.");
  $("hint-input").focus();
});

document.querySelectorAll(".phrase").forEach((btn) => {
  btn.addEventListener("click", () => {
    $("reply-input").value = btn.textContent.trim();
    $("reply-input").dispatchEvent(new Event("input"));
    $("reply-input").focus();
    announce("Phrase added to the reply box. Press Sign my reply to send it.");
  });
});

function syncCaptions(video, segments) {
  const line = $("reply-caption");
  const update = () => {
    const t = video.currentTime;
    const list = segments || [];
    const seg = list.find((s) => t >= s.start && t < s.end);
    if (seg) { line.textContent = seg.text; return; }
    // Before the first cue show nothing yet (not the last line);
    // after the final cue keep it on screen.
    if (list.length && t >= list[list.length - 1].end) {
      line.textContent = list[list.length - 1].text;
    } // else keep the full reply text already shown
  };
  video.ontimeupdate = update;
  update();
}

$("reply-btn").addEventListener("click", async () => {
  const text = $("reply-input").value.trim();
  if (!text) {
    showError($("reply-error"), { message: "Type a reply first." });
    $("reply-input").focus();
    return;
  }
  const btn = $("reply-btn");
  $("reply-error").hidden = true;
  busy(btn, true, "Generating signing…");
  announce("Generating the signing avatar. This can take a little while.");
  try {
    const data = await apiPost("/api/reply", {
      text, avatar: $("avatar-select").value,
    });
    $("reply-result").hidden = false;
    const video = $("avatar-video");
    if (data.video_url) {
      $("mock-avatar").hidden = true;
      video.hidden = false;
      video.innerHTML = "";
      video.src = data.video_url;
      const track = document.createElement("track");
      track.kind = "captions";
      track.label = "English";
      track.srclang = "en";
      track.src = data.captions_url;
      track.default = true;
      video.appendChild(track);
      video.load();
      // Caption line carries the full text immediately, before playback,
      // so the message is readable even if autoplay is blocked.
      $("reply-caption").textContent = data.text;
      video.play().catch(() => {});
      syncCaptions(video, data.segments);
    } else {
      // Mock mode: honest placeholder, captions carry the message.
      video.hidden = true;
      video.removeAttribute("src");
      $("mock-avatar").hidden = false;
      $("reply-caption").textContent = data.text;
    }
    renderSegments($("reply-segments"), data.segments);
    $("reply-result").scrollIntoView({ block: "nearest" });
    announce(`Signed reply ready: ${data.text}`);
    loadHistory();
  } catch (err) {
    showError($("reply-error"), err);
  } finally {
    busy(btn, false);
  }
});

/* ---------- history ---------- */
async function loadHistory() {
  try {
    const resp = await fetch("/api/history",
      { headers: { "X-CounterBridge-Session": sessionId } });
    const data = await resp.json();
    const items = data.items || [];
    $("history-empty").hidden = items.length > 0;
    const list = $("history-list");
    list.innerHTML = "";
    items.forEach((item) => {
      const li = document.createElement("li");
      li.className = item.direction;
      const meta = document.createElement("p");
      meta.className = "history-meta";
      const when = new Date(item.ts).toLocaleTimeString([], {
        hour: "2-digit", minute: "2-digit",
      });
      meta.textContent =
        `${item.direction === "customer" ? "Customer" : "Staff"} · ${when} `;
      if (item.mock) {
        const tag = document.createElement("span");
        tag.className = "mock-tag";
        tag.textContent = "MOCK";
        meta.appendChild(tag);
      }
      const body = document.createElement("p");
      body.className = "history-text";
      body.textContent = item.text;
      li.append(meta, body);
      list.appendChild(li);
    });
  } catch (e) { /* history is best-effort; panels still work */ }
}

$("clear-history-btn").addEventListener("click", async () => {
  try {
    await apiPost("/api/history/clear", {});
    loadHistory();
    announce("Conversation cleared.");
  } catch (err) {
    showError($("reply-error"), {
      message: "Could not clear the conversation. Check the connection.",
    });
  }
});

/* Keyboard shortcuts: Enter in the context box translates;
   Ctrl/Cmd+Enter in the reply box signs. */
$("hint-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !$("translate-btn").disabled) {
    e.preventDefault();
    $("translate-btn").click();
  }
});
$("reply-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    $("reply-btn").click();
  }
});

/* ---------- first-screen try path ---------- */
$("try-staff-btn").addEventListener("click", () => {
  const first = document.querySelector(".phrase");
  if (first) first.click(); // fills + focuses the reply box
  $("reply-btn").scrollIntoView({ block: "center" });
  announce("Phrase filled in. Press Sign my reply to see the avatar sign it.");
});
$("try-customer-btn").addEventListener("click", () => {
  $("camera-btn").scrollIntoView({ block: "center" });
  $("camera-btn").focus();
  announce("Press Start camera, record your signing, then Translate.");
});

/* ---------- boot ---------- */
(async () => {
  try {
    const resp = await fetch("/api/health");
    const health = await resp.json();
    if (health.mock) $("mock-banner").hidden = false;
  } catch (e) {
    $("offline-banner").hidden = false;
  }
  loadHistory();
})();
