#!/usr/bin/env python3
"""CounterBridge — two-way service-counter bridge for Deaf ASL customers
and hearing staff, powered by the Sign-Speak IRIS API.

Python 3.12 standard library only. No pip installs, no build step.

  Customer signs (camera / uploaded video)
      -> POST /sign/translations  (iris.5.glance)  -> English text + SRT
      -> POST /audio/speech       (tts.1)          -> spoken audio for staff
  Staff types a reply
      -> POST /sign/generations   (slg.3.md)       -> avatar signing video
                                                      + WebVTT captions

The Sign-Speak API key never reaches the browser. Locally it is injected
server-side via the Muse surrogate credential helper; on a hosted server
set SIGN_SPEAK_API_KEY in the environment instead.

Run:  DEMO_MODE=mock python3 server.py        # UI testing, zero API calls
      python3 server.py                        # live (needs credential)
"""

import base64
import binascii
import contextlib
import hashlib
import io
import ipaddress
import json
import math
import os
import re
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
API_BASE = "https://api.sign-speak.com/v1"
API_HOST = "api.sign-speak.com"

TRANSLATION_MODEL = "iris.5.glance"
GENERATION_MODEL = "slg.3.md"
SPEECH_MODEL = "tts.1"

MAX_VIDEO_BYTES = 25 * 1024 * 1024          # 25 MB upload cap
MAX_BODY_BYTES = 38 * 1024 * 1024           # base64 inflates ~4/3, plus JSON
MAX_TEXT_CHARS = 500                        # staff reply cap
MAX_HINT_CHARS = 200
# Above this size the video goes through POST /files + {file_id} instead of
# inline base64. FilePurpose enum verified in the OpenAPI spec: input|fine_tune.
INLINE_LIMIT_BYTES = 8 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024      # presigned avatar video cap
MAX_CAPTION_BYTES = 2 * 1024 * 1024
MAX_API_RESPONSE_BYTES = 32 * 1024 * 1024   # JSON / TTS audio from the API
MAX_CONCURRENT_JOBS = 8                     # flood guard: threads + upstream
MAX_CACHED_MEDIA_PER_KIND = 300             # disk guard for a long judging run
MAX_SEGMENTS = 200

VIDEO_MIMES = {"video/mp4", "video/webm", "video/quicktime", "video/x-m4v"}
VOICES = {"default-female", "default-male"}
AVATARS = {"default-female", "default-male",
           "v2-subject-1", "v2-subject-2", "v2-subject-3"}
ID_RE = re.compile(r"^[a-f0-9]{32}$")


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

def _env_int(name, default):
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _clamp(value, lo, hi, default):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, value))


class Config:
    def __init__(self, overrides=None):
        o = overrides or {}
        self.host = str(o.get("host", os.environ.get("HOST", "127.0.0.1"))
                        ).strip() or "127.0.0.1"
        port = _clamp(o.get("port", _env_int("PORT", 8080)), 0, 65535, 8080)
        self.port = port
        self.mock = o.get("mock",
                          os.environ.get("DEMO_MODE", "").strip().lower() == "mock")
        self.api_key = str(o.get(
            "api_key", os.environ.get("SIGN_SPEAK_API_KEY", ""))).strip()
        self.file_purpose = o.get(
            "file_purpose", os.environ.get("SIGN_SPEAK_FILE_PURPOSE", "input"))
        # Per-IP hourly limits: sized for judges who may share one NAT IP,
        # while the persisted global daily caps bound total credit burn.
        raw_limits = o.get("rate_limits", {
            "translation": _env_int("RATE_TRANSLATIONS_PER_HOUR", 12),
            "generation": _env_int("RATE_GENERATIONS_PER_HOUR", 12),
            "speech": _env_int("RATE_SPEECH_PER_HOUR", 30),
        })
        self.rate_limits = {
            kind: _clamp(raw_limits.get(kind, default), 0, 1000, default)
            for kind, default in (("translation", 12), ("generation", 12),
                                  ("speech", 30))
        }
        self.global_daily_cap = _clamp(
            o.get("global_daily_cap", _env_int("GLOBAL_DAILY_JOB_CAP", 100)),
            0, 100000, 100)
        self.global_daily_speech_cap = _clamp(
            o.get("global_daily_speech_cap",
                  _env_int("GLOBAL_DAILY_SPEECH_CAP", 200)), 0, 100000, 200)
        self.translation_timeout = _clamp(
            o.get("translation_timeout",
                  _env_int("TRANSLATION_TIMEOUT_SEC", 180)), 10, 900, 180)
        self.generation_timeout = _clamp(
            o.get("generation_timeout",
                  _env_int("GENERATION_TIMEOUT_SEC", 300)), 10, 900, 300)
        base = Path(o.get("base_dir", os.environ.get("COUNTERBRIDGE_HOME",
                                                     str(APP_DIR))))
        self.static_dir = APP_DIR / "static"
        self.data_dir = base / "data"
        self.logs_dir = base / "logs"
        self.cache_dir = base / "cache"
        for d in (self.data_dir, self.logs_dir,
                  self.cache_dir / "audio", self.cache_dir / "video",
                  self.cache_dir / "captions"):
            d.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------
# Pure helpers (unit-tested)
# --------------------------------------------------------------------------

def _safe_float(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def normalize_confidence(value):
    """API confidence -> float in [0, 1], or None when not reported.
    Accepts a 0-100 percentage shape too; anything else is dropped
    rather than shown to the customer as NaN%."""
    if value is None or isinstance(value, bool):
        return None
    number = _safe_float(value, default=-1.0)
    if number < 0:
        return None
    if number > 1:
        number = number / 100.0
    return round(max(0.0, min(1.0, number)), 4)


def normalize_segments(segments, fallback_text=None, fallback_end=5.0):
    """Defensively shape API segments: dicts only, finite times,
    end > start, bounded count/length, sorted. Malformed upstream
    data must degrade to captions, never crash the demo."""
    cleaned = []
    if isinstance(segments, list):
        for seg in segments[:MAX_SEGMENTS]:
            if not isinstance(seg, dict):
                continue
            text = " ".join(str(seg.get("text") or "").split())[:500]
            if not text:
                continue
            start = max(0.0, min(86400.0, _safe_float(seg.get("start"))))
            end = max(0.0, min(86400.0, _safe_float(seg.get("end"))))
            if end <= start:
                end = start + 1.0
            cleaned.append({"id": str(seg.get("id") or
                                      f"seg-{len(cleaned) + 1}")[:64],
                            "start": round(start, 3), "end": round(end, 3),
                            "text": text})
    cleaned.sort(key=lambda s: (s["start"], s["end"]))
    if not cleaned and fallback_text:
        end = max(1.0, _safe_float(fallback_end, 5.0))
        cleaned = [{"id": "seg-1", "start": 0.0, "end": round(end, 3),
                    "text": " ".join(str(fallback_text).split())[:500]}]
    return cleaned


def _fmt_ts(seconds, sep):
    seconds = max(0.0, min(86400.0, _safe_float(seconds)))
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def _clean_cue(text):
    # Cue text must not contain blank lines or the timing arrow.
    return " ".join(str(text or "").split()).replace("-->", "->")


def segments_to_vtt(segments):
    lines = ["WEBVTT", ""]
    for seg in normalize_segments(segments):
        lines.append(f"{_fmt_ts(seg['start'], '.')} --> "
                     f"{_fmt_ts(seg['end'], '.')}")
        lines.append(_clean_cue(seg["text"]))
        lines.append("")
    return "\n".join(lines)


def segments_to_srt(segments):
    lines = []
    for i, seg in enumerate(normalize_segments(segments), 1):
        lines.append(str(i))
        lines.append(f"{_fmt_ts(seg['start'], ',')} --> "
                     f"{_fmt_ts(seg['end'], ',')}")
        lines.append(_clean_cue(seg["text"]))
        lines.append("")
    return "\n".join(lines)


def sniff_video_mime(data):
    """Magic-byte check so a renamed non-video never burns API credit."""
    if len(data) >= 12 and data[4:8] == b"ftyp":
        brand = data[8:12]
        return "video/quicktime" if brand[:2] == b"qt" else "video/mp4"
    if data[:4] == b"\x1a\x45\xdf\xa3":       # EBML (WebM / Matroska)
        return "video/webm"
    return None


class ApiError(Exception):
    """An error already mapped to a friendly, client-safe shape."""

    def __init__(self, http_status, code, message, retry_after=None):
        super().__init__(message)
        self.http_status = http_status
        self.code = code
        self.message = message
        self.retry_after = retry_after

    def payload(self):
        err = {"code": self.code, "message": self.message}
        if self.retry_after:
            err["retry_after"] = self.retry_after
        return {"error": err}


def map_api_error(status, body, retry_after_header=None):
    """Map a Sign-Speak error response to (http_status, code, message,
    retry_after). Never forwards raw upstream detail to the browser."""
    code = ""
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            code = str(error.get("code") or "")
    if status == 402 or code in ("insufficient_credits", "quota_exceeded"):
        return (402, "credits_exhausted",
                "Demo credit exhausted. The signing service is out of "
                "credit for now — please ask staff for help another way, "
                "or try again later.", None)
    if status == 429 or code == "rate_limited":
        retry = None
        try:
            retry = int(retry_after_header) if retry_after_header else None
        except (TypeError, ValueError):
            retry = None
        return (429, "rate_limited",
                "The signing service is busy right now. Please wait a "
                "moment and try again.",
                max(1, min(3600, retry)) if retry and retry > 0 else 60)
    if status in (400, 422):
        return (400, "invalid_input",
                "That input could not be processed. Check the video or "
                "text and try again.", None)
    if status in (401, 403):
        return (502, "service_config",
                "The signing service is not configured correctly on this "
                "kiosk. Please tell staff.", None)
    if status == 404:
        return (502, "service_error",
                "The signing service lost track of that job. Please try "
                "again.", None)
    return (502, "service_error",
            "The signing service hit a problem. Please try again in a "
            "moment.", None)


class RateLimiter:
    """Per-IP sliding-window limiter, one bucket per job kind."""

    def __init__(self, limits, window_sec=3600):
        self.limits = dict(limits)
        self.window = window_sec
        self._hits = {}
        self._lock = threading.Lock()

    def check_and_record(self, ip, kind, now=None):
        """Returns (allowed, retry_after_seconds). Records only if allowed."""
        now = time.time() if now is None else now
        limit = self.limits.get(kind, 0)
        if limit <= 0:
            return (False, self.window)
        with self._lock:
            # Bound memory under IP churn: occasionally drop expired buckets.
            if len(self._hits) > 5000:
                cutoff_all = now - self.window
                self._hits = {k: v for k, v in self._hits.items()
                              if v and v[-1] > cutoff_all}
            bucket = self._hits.setdefault((str(ip)[:64], kind), deque())
            cutoff = now - self.window
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return (False, max(1, int(bucket[0] + self.window - now) + 1))
            bucket.append(now)
            return (True, None)


class DailyCap:
    """Global jobs-per-UTC-day cap, persisted so restarts don't reset it."""

    def __init__(self, path, cap):
        self.path = Path(path)
        self.cap = cap
        self._lock = threading.Lock()

    def _today(self, now=None):
        return datetime.fromtimestamp(
            time.time() if now is None else now, tz=timezone.utc
        ).strftime("%Y-%m-%d")

    def _read_state(self, today):
        state = {"date": today, "count": 0}
        try:
            saved = json.loads(self.path.read_text())
            if isinstance(saved, dict) and saved.get("date") == today:
                count = saved.get("count")
                if isinstance(count, int) and not isinstance(count, bool) \
                        and count >= 0:
                    state["count"] = count
        except (OSError, ValueError):
            pass
        return state

    def peek(self, now=None):
        """Jobs already consumed today (for /api/health; no side effects)."""
        with self._lock:
            return self._read_state(self._today(now))["count"]

    def try_consume(self, now=None):
        if self.cap <= 0:
            return False
        today = self._today(now)
        with self._lock:
            state = self._read_state(today)
            if state["count"] >= self.cap:
                return False
            state["count"] += 1
            tmp = self.path.with_suffix(".tmp")
            try:
                tmp.write_text(json.dumps(state))
                tmp.replace(self.path)
            except OSError:
                # Fail closed on credit, but say why: a read-only hosted
                # volume must not masquerade as "daily limit reached".
                raise ApiError(502, "service_config",
                               "This kiosk cannot save its demo-limit "
                               "counter (storage not writable). Please "
                               "tell staff.")
            return True


def mock_tone_wav(seconds=0.6, freq=660):
    """Honest mock audio: a short tone, NOT fake speech. The text on
    screen is the real output in mock mode."""
    buf = io.BytesIO()
    rate = 22050
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(9000 * math.sin(2 * math.pi * freq * i / rate)
                                  * (1 - i / (rate * seconds))))
            for i in range(int(rate * seconds)))
        w.writeframes(frames)
    return buf.getvalue()


# --------------------------------------------------------------------------
# Sign-Speak API client (server-side only; key never logged or sent out)
# --------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Authenticated requests must not follow redirects (credential safety)."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SignSpeakClient:
    def __init__(self, config):
        self.config = config
        self._opener = urllib.request.build_opener(_NoRedirect)
        self._log_lock = threading.Lock()

    def _log_call(self, endpoint, status, usage_seconds=None):
        """Credit discipline: one JSONL line per real API call."""
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "endpoint": endpoint,
            "status": status,
        }
        if usage_seconds is not None:
            entry["usage_input_seconds"] = usage_seconds
        try:
            with self._log_lock:
                with open(self.config.logs_dir / "api_calls.jsonl", "a") as f:
                    f.write(json.dumps(entry) + "\n")
        except OSError:
            pass  # logging must never break the demo path

    def request(self, method, path, json_body=None, raw_body=None,
                content_type=None, timeout=60):
        """Returns (status, headers_dict, body_bytes). Raises ApiError on
        transport failure. HTTP error statuses are returned, not raised,
        so callers map them uniformly."""
        url = API_BASE + path
        data = raw_body
        headers = {"Accept": "application/json",
                   "User-Agent": "CounterBridge/1.0"}
        if json_body is not None:
            data = json.dumps(json_body).encode()
            headers["Content-Type"] = "application/json"
        elif content_type:
            headers["Content-Type"] = content_type
        req = urllib.request.Request(url, data=data, headers=headers,
                                     method=method)
        if self.config.api_key:
            # Hosted deployment: judges' server has no Muse surrogate.
            req.add_header("Authorization", f"Bearer {self.config.api_key}")
        else:
            # Local Muse VM: surrogate credential injection, host-pinned.
            # On any other host without SIGN_SPEAK_API_KEY this import or
            # lookup fails: surface a friendly config error, never a crash
            # and never any credential detail.
            try:
                sys.path.insert(
                    0, "/opt/muse/skills/custom-connector-setup/bin")
                from dynamic_credentials import add_surrogate_to_request
                add_surrogate_to_request(req, "custom.sign-speak-v1",
                                         allowed_hosts=[API_HOST])
            except Exception:
                raise ApiError(502, "service_config",
                               "Live mode needs a Sign-Speak API key on "
                               "this server (set SIGN_SPEAK_API_KEY), or "
                               "run with DEMO_MODE=mock to rehearse.")
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                status, hdrs = resp.status, dict(resp.headers)
                body = resp.read(MAX_API_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as e:
            status, hdrs = e.code, dict(e.headers or {})
            body = e.read(MAX_API_RESPONSE_BYTES + 1)
        except (urllib.error.URLError, TimeoutError, OSError):
            self._log_call(path, 0)
            raise ApiError(504, "service_unreachable",
                           "Could not reach the signing service. Check the "
                           "connection and try again.")
        if len(body) > MAX_API_RESPONSE_BYTES:
            self._log_call(path, status)
            raise ApiError(502, "service_error",
                           "The signing service returned an unexpectedly "
                           "large response. Please try again.")
        usage_seconds = None
        try:
            parsed = json.loads(body)
            usage = parsed.get("usage") if isinstance(parsed, dict) else None
            if isinstance(usage, dict):
                usage_seconds = usage.get("input_seconds")
        except (ValueError, UnicodeDecodeError):
            pass
        self._log_call(path, status, usage_seconds)
        return status, hdrs, body

    def request_json(self, method, path, json_body=None, timeout=60):
        status, hdrs, body = self.request(method, path, json_body=json_body,
                                          timeout=timeout)
        try:
            parsed = json.loads(body) if body else {}
        except ValueError:
            parsed = {}
        if not isinstance(parsed, dict):
            parsed = {}
        if status >= 400:
            raise ApiError(*map_api_error(status, parsed,
                                          hdrs.get("Retry-After")))
        return parsed

    def poll_job(self, path, timeout_sec):
        """Poll a 202 job to completion with backoff. Returns final body."""
        deadline = time.time() + timeout_sec
        delay = 1.0
        while True:
            job = self.request_json("GET", path, timeout=30)
            if not isinstance(job, dict):
                raise ApiError(502, "service_error",
                               "The signing service returned an unreadable "
                               "result. Please try again.")
            status = str(job.get("status") or "").lower()
            if status == "completed":
                return job
            if status in ("failed", "canceled", "cancelled"):
                # Never forward the upstream message: it can carry
                # internal detail. The friendly line is enough at a kiosk.
                raise ApiError(422, "job_failed",
                               "The signing service could not complete "
                               "that job. Please try again with a shorter "
                               "clip or simpler reply.")
            if time.time() >= deadline:
                raise ApiError(504, "job_timeout",
                               "That took too long. Please try a shorter "
                               "clip or try again.")
            time.sleep(min(delay, max(0.1, deadline - time.time())))
            delay = min(delay * 1.5, 5.0)

    def upload_file(self, data, mime_type, filename="signing.mp4"):
        """POST /files (multipart). Returns the file object.
        Purpose enum verified from OpenAPI: "input" for inference media.
        UNTESTED live — parent runs the few live tests."""
        boundary = "----counterbridge" + uuid.uuid4().hex
        parts = []
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="purpose"\r\n\r\n{self.config.file_purpose}\r\n'.encode())
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="file"; filename="{filename}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n".encode() + data + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        status, hdrs, body = self.request(
            "POST", "/files", raw_body=b"".join(parts),
            content_type=f"multipart/form-data; boundary={boundary}",
            timeout=120)
        try:
            parsed = json.loads(body) if body else {}
        except ValueError:
            parsed = {}
        if not isinstance(parsed, dict):
            parsed = {}
        if status >= 400:
            raise ApiError(*map_api_error(status, parsed,
                                          hdrs.get("Retry-After")))
        return parsed

    def wait_file_ready(self, file_id, timeout_sec=90):
        deadline = time.time() + timeout_sec
        while True:
            info = self.request_json(
                "GET", f"/files/{urllib.parse.quote(str(file_id), safe='')}",
                timeout=30)
            state = info.get("status")
            if state == "ready":
                return info
            if state == "rejected":
                raise ApiError(400, "invalid_input",
                               "That video file was rejected. Try a "
                               "different recording.")
            if time.time() >= deadline:
                raise ApiError(504, "job_timeout",
                               "The video is still being processed. "
                               "Please try again shortly.")
            time.sleep(2.0)


def _check_presigned_url(url):
    parsed = urllib.parse.urlparse(url or "")
    if parsed.scheme != "https" or not parsed.hostname:
        raise ApiError(502, "service_error",
                       "The signing service returned an unusable file link.")
    try:
        ip = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        return  # a DNS name, not a literal IP
    if ip.is_private or ip.is_loopback or ip.is_link_local \
            or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
        raise ApiError(502, "service_error",
                       "The signing service returned an unusable file link.")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Presigned downloads may redirect (CDN), but every hop must stay
    https and off private/loopback literal hosts — no SSRF via redirect."""
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_presigned_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_presigned(url, max_bytes, timeout_sec=90):
    """Download a presigned output URL WITHOUT any auth header, so the
    demo keeps working after the URL expires. https only, size-capped,
    literal private/loopback hosts refused, total-time deadline so a
    slow-drip response cannot pin a thread through judging."""
    _check_presigned_url(url)
    opener = urllib.request.build_opener(_SafeRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": "CounterBridge/1.0"})
    deadline = time.time() + timeout_sec
    chunks, total = [], 0
    try:
        with opener.open(req, timeout=30) as resp:
            _check_presigned_url(resp.geturl())
            while True:
                if time.time() > deadline:
                    raise ApiError(504, "service_unreachable",
                                   "Downloading the result took too long. "
                                   "Please try again.")
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ApiError(502, "service_error",
                                   "The result file was unexpectedly large.")
                chunks.append(chunk)
    except ApiError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ApiError(502, "service_error",
                       "Could not download the result from the signing "
                       "service. Please try again.")
    return b"".join(chunks)


# --------------------------------------------------------------------------
# Local store: history + media cache
# --------------------------------------------------------------------------

class Store:
    def __init__(self, config):
        self.config = config
        self.history_path = config.data_dir / "history.json"
        self._lock = threading.Lock()

    @staticmethod
    def _session_tag(session):
        # Only a hash is stored: history is partitioned per visitor so a
        # public demo never shows one judge another visitor's conversation.
        if not session:
            return None
        return hashlib.sha256(session.encode()).hexdigest()[:32]

    def _all_history(self):
        try:
            data = json.loads(self.history_path.read_text())
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def history(self, session=None):
        tag = self._session_tag(session)
        return [{k: v for k, v in item.items() if k != "_session"}
                for item in self._all_history()
                if isinstance(item, dict) and item.get("_session") == tag]

    def add_history(self, entry, session=None):
        with self._lock:
            items = self._all_history()
            stored = dict(entry)
            stored["_session"] = self._session_tag(session)
            items.append(stored)
            items = items[-400:]  # kiosk log, not an archive
            tmp = self.history_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(items, indent=1))
            tmp.replace(self.history_path)
        return entry

    def clear_history(self, session=None):
        tag = self._session_tag(session)
        with self._lock:
            items = [i for i in self._all_history()
                     if not isinstance(i, dict) or i.get("_session") != tag]
            tmp = self.history_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(items, indent=1))
            tmp.replace(self.history_path)

    def save_media(self, kind, data, ext):
        media_id = uuid.uuid4().hex
        folder = self.config.cache_dir / kind
        path = folder / f"{media_id}.{ext}"
        tmp = folder / f".{media_id}.tmp"
        tmp.write_bytes(data)
        tmp.replace(path)  # never serve a half-written file
        self._prune(folder)
        return media_id

    @staticmethod
    def _prune(folder):
        """Keep the newest MAX_CACHED_MEDIA_PER_KIND files per kind so a
        multi-day judging run cannot fill the disk."""
        try:
            files = sorted((p for p in folder.iterdir() if p.is_file()),
                           key=lambda p: p.stat().st_mtime)
        except OSError:
            return
        for stale in files[:-MAX_CACHED_MEDIA_PER_KIND] \
                if len(files) > MAX_CACHED_MEDIA_PER_KIND else []:
            try:
                stale.unlink()
            except OSError:
                pass

    def media_path(self, kind, media_id, exts):
        if not ID_RE.match(media_id or ""):
            return None
        for ext in exts:
            path = self.config.cache_dir / kind / f"{media_id}.{ext}"
            if path.is_file():
                return path, ext
        return None


def now_iso():
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------------------
# Service logic (mock + live share the same response shapes)
# --------------------------------------------------------------------------

MOCK_TRANSLATION_TEXT = ("[MOCK] Hello, I would like a coffee with oat "
                         "milk, please.")
MOCK_SEGMENTS = [
    {"id": "mock-seg-1", "start": 0.0, "end": 1.8,
     "text": "[MOCK] Hello, I would like a coffee"},
    {"id": "mock-seg-2", "start": 1.8, "end": 3.4,
     "text": "with oat milk, please."},
]


class CounterBridgeService:
    def __init__(self, config):
        self.config = config
        self.client = SignSpeakClient(config)
        self.store = Store(config)
        self.limiter = RateLimiter(config.rate_limits)
        self.daily = DailyCap(config.data_dir / "daily_counter.json",
                              config.global_daily_cap)
        # Speech gets its own persisted daily cap: the direct /api/speech
        # endpoint must not be an uncapped credit hole beside the job cap.
        self.daily_speech = DailyCap(
            config.data_dir / "daily_speech_counter.json",
            config.global_daily_speech_cap)
        self.started_at = time.time()
        self._job_slots = threading.BoundedSemaphore(MAX_CONCURRENT_JOBS)

    # -- guards ------------------------------------------------------------
    @contextlib.contextmanager
    def _job_slot(self):
        """Bound concurrent upstream jobs. Checked BEFORE rate/daily
        counters so a busy rejection never burns a judge's allowance."""
        if not self._job_slots.acquire(blocking=False):
            raise ApiError(429, "busy",
                           "The kiosk is handling several requests right "
                           "now. Please wait a few seconds and try again.",
                           retry_after=15)
        try:
            yield
        finally:
            self._job_slots.release()

    def _guard(self, ip, kind):
        allowed, retry = self.limiter.check_and_record(ip, kind)
        if not allowed:
            raise ApiError(429, "rate_limited",
                           "Too many requests from this device. Please "
                           "wait before trying again.", retry_after=retry)
        if self.config.mock:
            return  # mock spends no credit; daily caps are exempt
        if kind in ("translation", "generation"):
            if not self.daily.try_consume():
                raise ApiError(429, "daily_cap",
                               "This kiosk has reached its daily demo "
                               "limit. Please ask staff for help another way.")
        elif kind == "speech":
            if not self.daily_speech.try_consume():
                raise ApiError(429, "daily_cap",
                               "This kiosk has reached its daily spoken-"
                               "audio limit. The text on screen is complete.")

    # -- customer: sign -> text + speech -----------------------------------
    def translate(self, ip, video_bytes, mime_type, hint, voice, session=None):
        with self._job_slot():
            return self._translate(ip, video_bytes, mime_type, hint, voice, session)

    def _translate(self, ip, video_bytes, mime_type, hint, voice, session=None):
        self._guard(ip, "translation")
        if self.config.mock:
            job = {"text": MOCK_TRANSLATION_TEXT, "confidence": None,
                   "segments": MOCK_SEGMENTS}
            srt = segments_to_srt(MOCK_SEGMENTS)
        else:
            job, srt = self._translate_live(video_bytes, mime_type, hint)
        text = str(job.get("text") or "").strip()[:4000]
        if not text:
            raise ApiError(422, "no_signing_detected",
                           "No signing was recognised in that clip. Face "
                           "the camera, keep hands in frame, and try again.")
        segments = normalize_segments(job.get("segments"),
                                      fallback_text=text)
        if not srt or not str(srt).strip():
            srt = segments_to_srt(segments)
        confidence = normalize_confidence(job.get("confidence"))
        audio_url, audio_note = self._speak(ip, text, voice)
        entry = self.store.add_history({
            "id": uuid.uuid4().hex, "ts": now_iso(), "direction": "customer",
            "text": text, "confidence": confidence,
            "segments": segments, "mock": self.config.mock,
        }, session=session)
        return {
            "id": entry["id"], "text": text,
            "confidence": confidence, "segments": segments,
            "srt": srt, "audio_url": audio_url, "audio_note": audio_note,
            "mock": self.config.mock,
        }

    def _translate_live(self, video_bytes, mime_type, hint):
        if len(video_bytes) > INLINE_LIMIT_BYTES:
            ext = {"video/mp4": "mp4", "video/webm": "webm",
                   "video/quicktime": "mov", "video/x-m4v": "m4v"}.get(
                       mime_type, "mp4")
            uploaded = self.client.upload_file(video_bytes, mime_type,
                                               f"signing.{ext}")
            file_id = uploaded.get("id")
            if not file_id:
                raise ApiError(502, "service_error",
                               "The video upload did not complete.")
            if uploaded.get("status") != "ready":
                self.client.wait_file_ready(file_id)
            media_input = {"file_id": file_id}
        else:
            media_input = {
                "data": base64.b64encode(video_bytes).decode(),
                "mime_type": mime_type,
            }
        payload = {"model": TRANSLATION_MODEL, "input": media_input,
                   "response_format": "srt"}
        if hint:
            payload["hint"] = hint
        created = self.client.request_json("POST", "/sign/translations",
                                           payload, timeout=120)
        job_id = created.get("id")
        if not job_id:
            raise ApiError(502, "service_error",
                           "The signing service did not start that job.")
        if created.get("status") == "completed":
            job = created
        else:
            job = self.client.poll_job(
                f"/sign/translations/{urllib.parse.quote(str(job_id), safe='')}",
                self.config.translation_timeout)
        srt = None
        caption = job.get("caption_file")
        if not isinstance(caption, dict):
            caption = {}
        if caption.get("url"):
            try:
                srt = download_presigned(
                    caption["url"], MAX_CAPTION_BYTES).decode("utf-8", "replace")
            except ApiError:
                srt = None  # fall back to locally generated SRT
        return job, srt

    def _speak(self, ip, text, voice):
        """TTS is best-effort: the text is already on screen, so a speech
        failure degrades to a note instead of losing the translation."""
        allowed, _ = self.limiter.check_and_record(ip, "speech")
        if not allowed:
            return None, "Spoken audio paused (rate limit); text above is complete."
        if not self.config.mock:
            try:
                if not self.daily_speech.try_consume():
                    return None, ("Spoken audio paused (daily limit); "
                                  "text above is complete.")
            except ApiError as e:
                return None, f"Spoken audio unavailable ({e.message})"
        spoken = text[:MAX_TEXT_CHARS]
        truncated = len(text) > MAX_TEXT_CHARS
        try:
            if self.config.mock:
                media_id = self.store.save_media("audio", mock_tone_wav(), "wav")
                return f"/api/audio/{media_id}", \
                    "Mock mode: tone only, not real speech."
            status, hdrs, body = self.client.request(
                "POST", "/audio/speech",
                json_body={"model": SPEECH_MODEL, "input": spoken,
                           "voice": voice},
                timeout=60)
            if status >= 400:
                try:
                    parsed = json.loads(body)
                except ValueError:
                    parsed = {}
                raise ApiError(*map_api_error(status, parsed,
                                              hdrs.get("Retry-After")))
            if not body:
                raise ApiError(502, "service_error", "Empty audio returned.")
            media_id = self.store.save_media("audio", body, "mp3")
            note = ("Spoken audio covers the first part; "
                    "text above is complete.") if truncated else None
            return f"/api/audio/{media_id}", note
        except ApiError as e:
            return None, f"Spoken audio unavailable ({e.message}) Text above is complete."

    def speech(self, ip, text, voice):
        with self._job_slot():
            return self._speech(ip, text, voice)

    def _speech(self, ip, text, voice):
        self._guard(ip, "speech")
        if self.config.mock:
            media_id = self.store.save_media("audio", mock_tone_wav(), "wav")
            return {"audio_url": f"/api/audio/{media_id}", "mock": True,
                    "audio_note": "Mock mode: tone only, not real speech."}
        status, hdrs, body = self.client.request(
            "POST", "/audio/speech",
            json_body={"model": SPEECH_MODEL, "input": text, "voice": voice},
            timeout=60)
        if status >= 400:
            try:
                parsed = json.loads(body)
            except ValueError:
                parsed = {}
            raise ApiError(*map_api_error(status, parsed,
                                          hdrs.get("Retry-After")))
        if not body:
            raise ApiError(502, "service_error",
                           "The signing service returned empty audio.")
        media_id = self.store.save_media("audio", body, "mp3")
        return {"audio_url": f"/api/audio/{media_id}", "mock": False}

    # -- staff: text -> avatar signing video + captions ---------------------
    def reply(self, ip, text, avatar, session=None):
        with self._job_slot():
            return self._reply(ip, text, avatar, session)

    def _reply(self, ip, text, avatar, session=None):
        self._guard(ip, "generation")
        if self.config.mock:
            # Honest mock: NO fake signing video. Captions + placeholder.
            words = text.split()
            segments, t = [], 0.0
            for i in range(0, len(words), 4):
                chunk = " ".join(words[i:i + 4])
                dur = max(1.2, len(chunk) * 0.09)
                segments.append({"id": f"mock-seg-{len(segments) + 1}",
                                 "start": round(t, 2),
                                 "end": round(t + dur, 2), "text": chunk})
                t += dur
            video_url = None
        else:
            job = self._reply_live(text, avatar)
            output = job.get("output")
            if not isinstance(output, dict):
                output = {}
            segments = normalize_segments(
                job.get("segments"), fallback_text=text,
                fallback_end=_safe_float(output.get("duration_sec"), 5.0))
            if not output.get("url"):
                raise ApiError(502, "service_error",
                               "The signing video was not returned.")
            # Proxy-download now: presigned URLs expire, the demo must not.
            video_bytes = download_presigned(output["url"], MAX_DOWNLOAD_BYTES)
            ext = "mp4"
            if "webm" in str(output.get("mime_type") or ""):
                ext = "webm"
            media_id = self.store.save_media("video", video_bytes, ext)
            video_url = f"/api/video/{media_id}"
        vtt = segments_to_vtt(segments)
        caption_id = self.store.save_media("captions", vtt.encode(), "vtt")
        entry = self.store.add_history({
            "id": uuid.uuid4().hex, "ts": now_iso(), "direction": "staff",
            "text": text, "segments": segments, "mock": self.config.mock,
        }, session=session)
        return {
            "id": entry["id"], "text": text, "segments": segments,
            "video_url": video_url,
            "captions_url": f"/api/captions/{caption_id}.vtt",
            "vtt": vtt, "mock": self.config.mock,
        }

    def _reply_live(self, text, avatar):
        payload = {"model": GENERATION_MODEL, "input": {"text": text},
                   "avatar": avatar, "size": "720p", "background": "original"}
        created = self.client.request_json("POST", "/sign/generations",
                                           payload, timeout=60)
        job_id = created.get("id")
        if not job_id:
            raise ApiError(502, "service_error",
                           "The signing service did not start that job.")
        if created.get("status") == "completed":
            return created
        return self.client.poll_job(
            f"/sign/generations/{urllib.parse.quote(str(job_id), safe='')}",
            self.config.generation_timeout)


# --------------------------------------------------------------------------
# HTTP layer
# --------------------------------------------------------------------------

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    # Labelled dummy test clip (our own avatar generation, label burned
    # in) so a judge with no camera/ASL can still try sign -> text.
    "/test-clip.mp4": ("test-clip.mp4", "video/mp4"),
}

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data: blob:; media-src 'self' blob:; "
        "connect-src 'self'; base-uri 'none'; form-action 'self'; "
        "frame-ancestors 'none'; object-src 'none'"),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}


def make_handler(service):
    config = service.config

    class Handler(BaseHTTPRequestHandler):
        server_version = "CounterBridge/1.0"
        protocol_version = "HTTP/1.1"
        timeout = 60  # socket inactivity; long upstream polls don't read

        # -- plumbing -------------------------------------------------------
        def log_message(self, fmt, *args):  # concise, never bodies/keys
            path = "".join(c for c in self.path.split("?")[0]
                           if c.isprintable())[:200]
            sys.stderr.write(f"{self.address_string()} "
                             f"{self.command} {path} {fmt % args}\n")

        def _send(self, status, body, content_type, extra=None):
            if isinstance(body, str):
                body = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for k, v in SECURITY_HEADERS.items():
                self.send_header(k, v)
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _send_json(self, status, obj, extra=None):
            self._send(status, json.dumps(obj),
                       "application/json; charset=utf-8", extra)

        def _send_error(self, err):
            extra = {}
            if err.retry_after:
                extra["Retry-After"] = str(err.retry_after)
            self._send_json(err.http_status, err.payload(), extra)

        def _content_length(self):
            try:
                return int(self.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                self.close_connection = True
                raise ApiError(400, "invalid_input",
                               "That request could not be read.")

        def _read_json(self):
            length = self._content_length()
            if length <= 0:
                raise ApiError(400, "invalid_input", "Empty request.")
            if length > MAX_BODY_BYTES:
                # Body stays unread: close so leftover bytes are never
                # parsed as the next request on a keep-alive connection.
                self.close_connection = True
                raise ApiError(413, "too_large",
                               "That file is too large. Keep clips under "
                               "25 MB (about a minute of signing).")
            raw = self.rfile.read(length)
            if len(raw) < length:
                self.close_connection = True
                raise ApiError(400, "invalid_input",
                               "The request was cut short. Please retry.")
            try:
                data = json.loads(raw)
            except ValueError:
                raise ApiError(400, "invalid_input",
                               "Request was not valid JSON.")
            if not isinstance(data, dict):
                raise ApiError(400, "invalid_input", "Request must be an object.")
            return data

        @property
        def _ip(self):
            # Behind a trusted proxy only if the operator opts in; default
            # is the socket peer so rate limits cannot be spoofed.
            if os.environ.get("TRUST_PROXY_HEADERS") == "1":
                fwd = self.headers.get("X-Forwarded-For", "")
                candidate = fwd.split(",")[0].strip()[:64]
                try:
                    return str(ipaddress.ip_address(candidate))
                except ValueError:
                    pass  # spoofed/garbled header: fall back to socket peer
            return self.client_address[0]

        def _session(self):
            raw = self.headers.get("X-CounterBridge-Session", "").strip()
            return raw if re.fullmatch(r"[A-Za-z0-9_-]{8,128}", raw) else None

        # -- routes ----------------------------------------------------------
        def _dispatch(self, fn):
            try:
                fn()
            except ApiError as e:
                self._send_error(e)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True
            except Exception as e:  # judge-proof: friendly JSON, never a drop
                self.close_connection = True
                sys.stderr.write(f"unhandled {type(e).__name__} on "
                                 f"{self.command} "
                                 f"{self.path.split('?')[0][:200]}\n")
                try:
                    self._send_error(ApiError(
                        500, "server_error",
                        "Something went wrong on this kiosk. Please try "
                        "again, or ask staff for help another way."))
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

        def do_GET(self):
            self._dispatch(self._get)

        def do_HEAD(self):
            self._dispatch(self._get)  # _send suppresses the body

        def do_POST(self):
            self._dispatch(self._post)

        def do_DELETE(self):
            def handle():
                if urllib.parse.urlparse(self.path).path == "/api/history":
                    service.store.clear_history(self._session())
                    self._send_json(200, {"ok": True})
                else:
                    raise ApiError(404, "not_found", "Not found.")
            self._dispatch(handle)

        def _method_not_allowed(self):
            self.close_connection = True
            self._dispatch(lambda: (_ for _ in ()).throw(ApiError(
                405, "method_not_allowed", "That action is not supported.")))

        do_PUT = _method_not_allowed
        do_PATCH = _method_not_allowed
        do_OPTIONS = _method_not_allowed

        def _get(self):
            path = urllib.parse.urlparse(self.path).path
            if path in STATIC_FILES:
                name, ctype = STATIC_FILES[path]
                file_path = config.static_dir / name
                if not file_path.is_file():
                    raise ApiError(404, "not_found", "Not found.")
                self._send(200, file_path.read_bytes(), ctype,
                           {"Cache-Control": "no-cache"})
                return
            if path == "/api/health":
                # No upstream probe: health checks must never spend credit.
                # credential names the route only, never any key material.
                self._send_json(200, {
                    "ok": True, "app": "CounterBridge", "version": "1.1",
                    "build": "2026-12-26-judge-test-clip",
                    "mock": config.mock,
                    "mode": "mock" if config.mock else "live",
                    "credential": ("mock" if config.mock else
                                   "env" if config.api_key else "surrogate"),
                    "uptime_sec": int(time.time() - service.started_at),
                    "limits_per_hour": config.rate_limits,
                    "global_daily_cap": config.global_daily_cap,
                    "daily_jobs_used": service.daily.peek(),
                    "global_daily_speech_cap":
                        config.global_daily_speech_cap,
                    "daily_speech_used": service.daily_speech.peek(),
                    "upstream_checked": False,
                }, {"Cache-Control": "no-store"})
                return
            if path == "/api/history":
                self._send_json(200, {"items": service.store.history(self._session())})
                return
            m = re.match(r"^/api/(audio|video|captions)/([a-f0-9]{32})"
                         r"(?:\.(?:mp3|wav|mp4|webm|vtt))?$", path)
            if m:
                kind, media_id = m.group(1), m.group(2)
                exts = {"audio": ["mp3", "wav"], "video": ["mp4", "webm"],
                        "captions": ["vtt"]}[kind]
                found = service.store.media_path(kind, media_id, exts)
                if not found:
                    raise ApiError(404, "not_found", "That media has expired.")
                file_path, ext = found
                ctype = {"mp3": "audio/mpeg", "wav": "audio/wav",
                         "mp4": "video/mp4", "webm": "video/webm",
                         "vtt": "text/vtt; charset=utf-8"}[ext]
                self._send_file(file_path, ctype)
                return
            raise ApiError(404, "not_found", "Not found.")

        def _send_file(self, file_path, content_type):
            """Serve a cached media file with single-range support so the
            avatar video can seek / stream instead of full-download."""
            size = file_path.stat().st_size
            range_header = self.headers.get("Range", "")
            m = re.match(r"bytes=(\d*)-(\d*)$", range_header.strip())
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                    end = size - 1
                if start > end or start >= size:
                    self._send(416, b"", content_type,
                               {"Content-Range": f"bytes */{size}"})
                    return
                end = min(end, size - 1)
                with open(file_path, "rb") as f:
                    f.seek(start)
                    body = f.read(end - start + 1)
                self._send(206, body, content_type, {
                    "Content-Range": f"bytes {start}-{end}/{size}",
                    "Accept-Ranges": "bytes",
                    "Cache-Control": "private, max-age=3600",
                })
                return
            self._send(200, file_path.read_bytes(), content_type,
                       {"Accept-Ranges": "bytes",
                        "Cache-Control": "private, max-age=3600"})

        def _post(self):
            path = urllib.parse.urlparse(self.path).path
            if path == "/api/history/clear":
                self._read_json_lenient()
                service.store.clear_history(self._session())
                self._send_json(200, {"ok": True})
                return
            if path == "/api/translate":
                data = self._read_json()
                video_bytes, mime = self._decode_video(data)
                hint_raw = data.get("hint")
                hint = hint_raw.strip()[:MAX_HINT_CHARS] \
                    if isinstance(hint_raw, str) else ""
                voice = data.get("voice") or "default-female"
                if not isinstance(voice, str) or voice not in VOICES:
                    raise ApiError(400, "invalid_input", "Unknown voice.")
                result = service.translate(self._ip, video_bytes, mime,
                                           hint or None, voice, session=self._session())
                self._send_json(200, result)
                return
            if path == "/api/reply":
                data = self._read_json()
                text_raw = data.get("text")
                text = text_raw.strip() if isinstance(text_raw, str) else ""
                if not text:
                    raise ApiError(400, "invalid_input",
                                   "Type a reply first.")
                if len(text) > MAX_TEXT_CHARS:
                    raise ApiError(400, "invalid_input",
                                   f"Keep replies under {MAX_TEXT_CHARS} "
                                   "characters so signing stays clear.")
                avatar = data.get("avatar") or "v2-subject-1"
                if not isinstance(avatar, str) or avatar not in AVATARS:
                    raise ApiError(400, "invalid_input", "Unknown avatar.")
                self._send_json(200, service.reply(self._ip, text, avatar, session=self._session()))
                return
            if path == "/api/speech":
                data = self._read_json()
                text_raw = data.get("text")
                text = text_raw.strip() if isinstance(text_raw, str) else ""
                if not text or len(text) > MAX_TEXT_CHARS:
                    raise ApiError(400, "invalid_input",
                                   f"Text must be 1-{MAX_TEXT_CHARS} characters.")
                voice = data.get("voice") or "default-female"
                if not isinstance(voice, str) or voice not in VOICES:
                    raise ApiError(400, "invalid_input", "Unknown voice.")
                self._send_json(200, service.speech(self._ip, text, voice))
                return
            self.close_connection = True  # body unread; don't reuse socket
            raise ApiError(404, "not_found", "Not found.")

        def _read_json_lenient(self):
            length = self._content_length()
            if 0 < length <= MAX_BODY_BYTES:
                self.rfile.read(length)
            elif length > MAX_BODY_BYTES:
                self.close_connection = True

        def _decode_video(self, data):
            mime = str(data.get("mime_type") or "").split(";")[0].strip().lower()
            if mime not in VIDEO_MIMES:
                raise ApiError(400, "invalid_input",
                               "Please send an MP4, WebM or MOV video.")
            encoded = data.get("video_base64") or ""
            if not encoded or not isinstance(encoded, str):
                raise ApiError(400, "invalid_input", "No video was received.")
            if encoded.startswith("data:") and "," in encoded:
                encoded = encoded.split(",", 1)[1]  # tolerate data URLs
            encoded = "".join(encoded.split())
            # Reject oversize before decoding (base64 is ~4/3 of raw size).
            if len(encoded) > (MAX_VIDEO_BYTES * 4 // 3) + 1024:
                raise ApiError(413, "too_large",
                               "That clip is over 25 MB. Record a shorter "
                               "clip (about a minute of signing).")
            try:
                video_bytes = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError):
                raise ApiError(400, "invalid_input",
                               "The video data was corrupted in transit.")
            if not video_bytes:
                raise ApiError(400, "invalid_input", "No video was received.")
            if len(video_bytes) > MAX_VIDEO_BYTES:
                raise ApiError(413, "too_large",
                               "That clip is over 25 MB. Record a shorter "
                               "clip (about a minute of signing).")
            sniffed = sniff_video_mime(video_bytes)
            if sniffed is None:
                raise ApiError(400, "invalid_input",
                               "That file does not look like a video. "
                               "Please record or upload an MP4/WebM clip.")
            # Trust the bytes over the label (browsers mislabel MOV/WebM).
            return video_bytes, sniffed

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True   # fast restart during judging, no TIME_WAIT
    request_queue_size = 64


def create_server(config=None):
    config = config or Config()
    service = CounterBridgeService(config)
    httpd = _Server((config.host, config.port), make_handler(service))
    return httpd, service


def credential_warning(config):
    """Startup warning for a fresh clone run live with no key configured.

    Without this, `python3 server.py` on a judge's machine looks healthy
    (health says live) and only fails on the first click. Mock mode and
    env-key live mode need no warning; the Muse VM surrogate route is
    the one case where live-without-env-key still works, so the wording
    names it instead of claiming failure.
    """
    if config.mock or config.api_key:
        return None
    return ("WARNING: live mode with no SIGN_SPEAK_API_KEY set. Live calls "
            "will fail unless this machine has the team's surrogate "
            "credential. For a zero-credit rehearsal restart with "
            "DEMO_MODE=mock python3 server.py")


def main():
    config = Config()
    warning = credential_warning(config)
    if warning:
        print(warning, flush=True)
    httpd, _ = create_server(config)
    mode = "MOCK (no API calls)" if config.mock else "LIVE"
    print(f"CounterBridge [{mode}] listening on "
          f"http://{config.host}:{httpd.server_address[1]}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
