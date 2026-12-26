#!/usr/bin/env python3
"""CounterBridge tests — stdlib unittest only, mock mode, zero API calls.

Run:  python3 -m unittest discover -s tests -v     (from the repo root)
"""
import base64
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402

FAKE_MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
FAKE_WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 64


class TestPureHelpers(unittest.TestCase):
    def test_credential_warning_fresh_clone(self):
        live_no_key = server.Config({"mock": False, "api_key": ""})
        self.assertIn("DEMO_MODE=mock",
                      server.credential_warning(live_no_key))
        self.assertIsNone(server.credential_warning(
            server.Config({"mock": True, "api_key": ""})))
        self.assertIsNone(server.credential_warning(
            server.Config({"mock": False, "api_key": "test-key"})))

    def test_vtt_format_and_escaping(self):
        vtt = server.segments_to_vtt([
            {"start": 0, "end": 1.5, "text": "Hello --> there\nfriend"},
            {"start": 3661.25, "end": 3661.25, "text": "Later"},
        ])
        self.assertTrue(vtt.startswith("WEBVTT\n"))
        self.assertIn("00:00:00.000 --> 00:00:01.500", vtt)
        self.assertIn("Hello -> there friend", vtt)
        self.assertNotIn("Hello -->", vtt)
        # zero-length cue is stretched, hour formatting works
        self.assertIn("01:01:01.250 --> 01:01:02.250", vtt)

    def test_srt_format(self):
        srt = server.segments_to_srt(
            [{"start": 1, "end": 2.5, "text": "Hi"}])
        self.assertIn("1\n00:00:01,000 --> 00:00:02,500\nHi", srt)

    def test_sniff_video_mime(self):
        self.assertEqual(server.sniff_video_mime(FAKE_MP4), "video/mp4")
        self.assertEqual(server.sniff_video_mime(FAKE_WEBM), "video/webm")
        self.assertIsNone(server.sniff_video_mime(b"not a video at all"))
        self.assertIsNone(server.sniff_video_mime(b""))

    def test_error_mapping(self):
        status, code, msg, _ = server.map_api_error(
            402, {"error": {"code": "insufficient_credits"}})
        self.assertEqual((status, code), (402, "credits_exhausted"))
        self.assertIn("credit exhausted", msg.lower())

        status, code, _, retry = server.map_api_error(429, {}, "17")
        self.assertEqual((status, code, retry), (429, "rate_limited", 17))
        _, _, _, retry = server.map_api_error(429, {})
        self.assertEqual(retry, 60)  # sane default

        self.assertEqual(server.map_api_error(401, {})[1], "service_config")
        self.assertEqual(server.map_api_error(400, {})[0], 400)
        self.assertEqual(server.map_api_error(500, {})[0], 502)
        # raw upstream messages never leak through the mapper
        _, _, msg, _ = server.map_api_error(
            500, {"error": {"message": "secret internal detail"}})
        self.assertNotIn("secret", msg)


class TestRateLimiter(unittest.TestCase):
    def test_limit_and_window_expiry(self):
        limiter = server.RateLimiter({"translation": 2}, window_sec=3600)
        self.assertEqual(limiter.check_and_record("1.2.3.4", "translation",
                                                  now=1000), (True, None))
        self.assertTrue(limiter.check_and_record("1.2.3.4", "translation",
                                                 now=1100)[0])
        allowed, retry = limiter.check_and_record("1.2.3.4", "translation",
                                                  now=1200)
        self.assertFalse(allowed)
        self.assertEqual(retry, 1000 + 3600 - 1200 + 1)
        # other IP and other kind are independent buckets
        self.assertTrue(limiter.check_and_record("5.6.7.8", "translation",
                                                 now=1200)[0])
        # after the window slides past the first hit, allowed again
        self.assertTrue(limiter.check_and_record("1.2.3.4", "translation",
                                                 now=1000 + 3601)[0])

    def test_zero_limit_blocks(self):
        limiter = server.RateLimiter({"speech": 0})
        self.assertFalse(limiter.check_and_record("1.1.1.1", "speech")[0])


class TestDailyCap(unittest.TestCase):
    def test_cap_persists_and_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "daily.json"
            cap = server.DailyCap(path, 2)
            self.assertTrue(cap.try_consume())
            self.assertTrue(cap.try_consume())
            self.assertFalse(cap.try_consume())
            # a fresh instance (restart) sees the same count
            self.assertFalse(server.DailyCap(path, 2).try_consume())


class MockServerCase(unittest.TestCase):
    """In-process server on an ephemeral port, mock mode, temp data dir."""

    rate_limits = {"translation": 6, "generation": 6, "speech": 20}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        config = server.Config(overrides={
            "host": "127.0.0.1", "port": 0, "mock": True,
            "base_dir": self.tmp.name,
            "rate_limits": dict(self.rate_limits),
        })
        self.httpd, self.service = server.create_server(config)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def request(self, method, path, payload=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        body = json.dumps(payload) if payload is not None else None
        conn.request(method, path, body=body,
                     headers={"Content-Type": "application/json",
                              **(headers or {})})
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp.status, dict(resp.getheaders()), raw

    def post_json(self, path, payload):
        status, _, raw = self.request("POST", path, payload)
        return status, json.loads(raw)


class TestMockEndpoints(MockServerCase):
    def test_health_labels_mock(self):
        status, _, raw = self.request("GET", "/api/health")
        data = json.loads(raw)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(data["mock"])
        self.assertEqual(data["credential"], "mock")

    def test_index_served_with_security_headers(self):
        status, headers, raw = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"CounterBridge", raw)
        self.assertIn("Content-Security-Policy", headers)

    def test_mock_translate_full_flow(self):
        status, data = self.post_json("/api/translate", {
            "video_base64": base64.b64encode(FAKE_MP4).decode(),
            "mime_type": "video/mp4", "hint": "coffee order",
        })
        self.assertEqual(status, 200)
        self.assertTrue(data["mock"])
        self.assertIn("[MOCK]", data["text"])
        self.assertTrue(data["segments"])
        self.assertIn("-->", data["srt"])
        self.assertTrue(data["audio_url"].startswith("/api/audio/"))
        # mock audio is actually playable bytes (WAV tone, labelled)
        status, headers, raw = self.request("GET", data["audio_url"])
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "audio/wav")
        self.assertEqual(raw[:4], b"RIFF")
        # history recorded the customer turn
        _, _, raw = self.request("GET", "/api/history")
        items = json.loads(raw)["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["direction"], "customer")
        self.assertTrue(items[0]["mock"])

    def test_mock_reply_no_fake_video_but_captions(self):
        status, data = self.post_json("/api/reply", {
            "text": "Your order will be ready in five minutes.",
            "avatar": "v2-subject-1",
        })
        self.assertEqual(status, 200)
        self.assertTrue(data["mock"])
        self.assertIsNone(data["video_url"])  # never fake signing
        self.assertTrue(data["vtt"].startswith("WEBVTT"))
        status, headers, raw = self.request("GET", data["captions_url"])
        self.assertEqual(status, 200)
        self.assertIn("text/vtt", headers["Content-Type"])
        self.assertIn(b"five minutes", raw)

    def test_validation_rejects_bad_inputs(self):
        # wrong mime allowlist
        status, data = self.post_json("/api/translate", {
            "video_base64": base64.b64encode(FAKE_MP4).decode(),
            "mime_type": "text/plain"})
        self.assertEqual(status, 400)
        # mime lies, bytes are not video (magic-byte check)
        status, data = self.post_json("/api/translate", {
            "video_base64": base64.b64encode(b"hello world, not video").decode(),
            "mime_type": "video/mp4"})
        self.assertEqual(status, 400)
        # reply too long / empty / bad avatar
        self.assertEqual(self.post_json(
            "/api/reply", {"text": "x" * 501})[0], 400)
        self.assertEqual(self.post_json(
            "/api/reply", {"text": "  "})[0], 400)
        self.assertEqual(self.post_json(
            "/api/reply", {"text": "hi", "avatar": "nope"})[0], 400)

    def test_history_clear(self):
        self.post_json("/api/reply", {"text": "Hello there."})
        status, _ = self.post_json("/api/history/clear", {})
        self.assertEqual(status, 200)
        _, _, raw = self.request("GET", "/api/history")
        self.assertEqual(json.loads(raw)["items"], [])

    def test_history_isolated_per_session(self):
        a = {"X-CounterBridge-Session": "session-aaaa-1111"}
        b = {"X-CounterBridge-Session": "session-bbbb-2222"}
        self.request("POST", "/api/reply", {"text": "For A only."}, a)
        _, _, raw = self.request("GET", "/api/history", headers=b)
        self.assertEqual(json.loads(raw)["items"], [])
        _, _, raw = self.request("GET", "/api/history", headers=a)
        items = json.loads(raw)["items"]
        self.assertEqual([i["text"] for i in items], ["For A only."])
        self.assertNotIn("_session", items[0])
        # Clearing B must not wipe A; no-session bucket stays separate.
        self.request("POST", "/api/history/clear", {}, b)
        _, _, raw = self.request("GET", "/api/history", headers=a)
        self.assertEqual(len(json.loads(raw)["items"]), 1)
        _, _, raw = self.request("GET", "/api/history")
        self.assertEqual(json.loads(raw)["items"], [])


    def test_media_id_traversal_blocked(self):
        for path in ("/api/audio/../../server.py",
                     "/api/video/not-a-real-id",
                     "/api/captions/" + "0" * 32 + ".vtt"):
            status, _, _ = self.request("GET", path)
            self.assertEqual(status, 404, path)

    def test_range_request_on_media(self):
        _, data = self.post_json("/api/speech", {"text": "Hello."})
        status, headers, raw = self.request(
            "GET", data["audio_url"], headers={"Range": "bytes=0-9"})
        self.assertEqual(status, 206)
        self.assertEqual(len(raw), 10)
        self.assertTrue(headers["Content-Range"].startswith("bytes 0-9/"))


class TestRateLimitIntegration(MockServerCase):
    rate_limits = {"translation": 1, "generation": 6, "speech": 20}

    def test_second_translation_rate_limited(self):
        payload = {"video_base64": base64.b64encode(FAKE_MP4).decode(),
                   "mime_type": "video/mp4"}
        self.assertEqual(self.post_json("/api/translate", payload)[0], 200)
        status, data = self.post_json("/api/translate", payload)
        self.assertEqual(status, 429)
        self.assertEqual(data["error"]["code"], "rate_limited")
        self.assertGreater(data["error"]["retry_after"], 0)


class TestJudgeProofing(unittest.TestCase):
    """Regressions from the judge-proofing pass: malformed upstream data,
    credit guards, and friendly failure shapes."""

    def test_normalize_segments_and_confidence(self):
        segs = server.normalize_segments([
            {"start": "2", "end": 1, "text": "  second  "},
            {"start": 0, "end": 1.5, "text": "first"},
            "not-a-dict", {"start": float("nan"), "end": None, "text": ""},
            {"start": -5, "end": 999999, "text": "clamped"},
        ])
        self.assertEqual([s["text"] for s in segs],
                         ["first", "clamped", "second"])
        self.assertTrue(all(s["end"] > s["start"] for s in segs))
        self.assertEqual(server.normalize_segments(None, "fallback")[0]["text"],
                         "fallback")
        self.assertEqual(server.normalize_confidence(87), 0.87)
        self.assertEqual(server.normalize_confidence(0.5), 0.5)
        self.assertIsNone(server.normalize_confidence("high"))
        self.assertIsNone(server.normalize_confidence(None))

    def test_error_mapping_robust_shapes(self):
        # error as a bare string used to crash the mapper
        self.assertEqual(server.map_api_error(500, {"error": "boom"})[0], 502)
        # absurd Retry-After is clamped to something a kiosk can show
        self.assertEqual(server.map_api_error(429, {}, "999999")[3], 3600)
        self.assertEqual(server.map_api_error(429, {}, "-5")[3], 60)

    def test_daily_cap_corrupt_state_and_peek(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "daily.json"
            path.write_text('{"date": "2999-01-01", "count": "lots"}')
            cap = server.DailyCap(path, 2)
            self.assertEqual(cap.peek(), 0)
            self.assertTrue(cap.try_consume())
            self.assertEqual(cap.peek(), 1)
            self.assertFalse(server.DailyCap(path, 0).try_consume())

    def test_presigned_url_guard(self):
        for bad in ("http://example.com/x.mp4", "https://127.0.0.1/x.mp4",
                    "https://10.0.0.5/x.mp4", "https://[::1]/x.mp4", "", None):
            with self.assertRaises(server.ApiError, msg=str(bad)):
                server._check_presigned_url(bad)
        server._check_presigned_url("https://cdn.example.com/x.mp4")  # ok

    def test_failed_job_never_leaks_upstream_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = server.Config(overrides={
                "mock": True, "base_dir": tmp})
            client = server.SignSpeakClient(config)
            client.request_json = lambda *a, **k: {
                "status": "failed",
                "error": {"message": "secret internal detail"}}
            with self.assertRaises(server.ApiError) as ctx:
                client.poll_job("/sign/generations/x", 10)
            self.assertNotIn("secret", ctx.exception.message)

    def test_config_defaults_sized_for_judging(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = server.Config(overrides={"base_dir": tmp})
            self.assertEqual(config.rate_limits,
                             {"translation": 12, "generation": 12,
                              "speech": 30})
            self.assertEqual(config.global_daily_cap, 100)
            self.assertEqual(config.global_daily_speech_cap, 200)
            clamped = server.Config(overrides={
                "base_dir": tmp, "rate_limits": {"translation": -3}})
            self.assertEqual(clamped.rate_limits["translation"], 0)
            self.assertEqual(clamped.rate_limits["generation"], 12)

    def test_speech_daily_cap_blocks_before_any_api_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = server.Config(overrides={
                "mock": False, "base_dir": tmp,
                "global_daily_speech_cap": 0})
            service = server.CounterBridgeService(config)
            with self.assertRaises(server.ApiError) as ctx:
                service.speech("1.2.3.4", "Hello.", "default-female")
            self.assertEqual(ctx.exception.code, "daily_cap")

    def test_busy_slot_rejects_without_burning_daily_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = server.Config(overrides={
                "mock": False, "base_dir": tmp})
            service = server.CounterBridgeService(config)
            held = [service._job_slots.acquire(blocking=False)
                    for _ in range(server.MAX_CONCURRENT_JOBS)]
            try:
                with self.assertRaises(server.ApiError) as ctx:
                    service.reply("1.2.3.4", "Hello.", "v2-subject-1")
                self.assertEqual(ctx.exception.code, "busy")
                self.assertEqual(service.daily.peek(), 0)
            finally:
                for _ in held:
                    service._job_slots.release()

    def test_cache_prune_bounds_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = server.Config(overrides={"mock": True, "base_dir": tmp})
            store = server.Store(config)
            old = server.MAX_CACHED_MEDIA_PER_KIND
            server.MAX_CACHED_MEDIA_PER_KIND = 3
            try:
                for _ in range(5):
                    store.save_media("audio", b"x", "mp3")
            finally:
                server.MAX_CACHED_MEDIA_PER_KIND = old
            self.assertEqual(
                len(list((config.cache_dir / "audio").iterdir())), 3)


class TestMockEndpointsJudgeProofing(MockServerCase):
    def test_health_reports_caps_and_mode(self):
        status, headers, raw = self.request("GET", "/api/health")
        data = json.loads(raw)
        self.assertEqual(status, 200)
        self.assertEqual(data["mode"], "mock")
        self.assertFalse(data["upstream_checked"])  # health spends nothing
        self.assertTrue(data["build"])  # live build marker for deploy proof
        self.assertIn("daily_jobs_used", data)
        self.assertIn("daily_speech_used", data)
        self.assertEqual(headers.get("Cache-Control"), "no-store")

    def test_head_and_method_not_allowed_are_json(self):
        status, _, raw = self.request("HEAD", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(raw, b"")
        status, _, raw = self.request("PUT", "/api/reply", {"text": "hi"})
        self.assertEqual(status, 405)
        self.assertEqual(json.loads(raw)["error"]["code"],
                         "method_not_allowed")

    def test_type_guards_and_data_url_base64(self):
        # unhashable voice/avatar used to 500; now a friendly 400
        self.assertEqual(self.post_json(
            "/api/reply", {"text": "hi", "avatar": ["x"]})[0], 400)
        self.assertEqual(self.post_json(
            "/api/speech", {"text": "hi", "voice": {"x": 1}})[0], 400)
        self.assertEqual(self.post_json(
            "/api/reply", {"text": {"not": "text"}})[0], 400)
        status, data = self.post_json("/api/translate", {
            "video_base64": "data:video/mp4;base64,"
                            + base64.b64encode(FAKE_MP4).decode(),
            "mime_type": "video/mp4"})
        self.assertEqual(status, 200)
        self.assertTrue(data["mock"])

    def test_static_accessibility_markers(self):
        root = Path(__file__).resolve().parent.parent / "static"
        html = (root / "index.html").read_text()
        css = (root / "styles.css").read_text()
        js = (root / "app.js").read_text()
        self.assertIn("[hidden] { display: none !important; }", css)
        self.assertIn(".file-label:focus-within", css)
        self.assertIn('id="offline-banner"', html)
        self.assertIn('tabindex="-1"', html)  # skip-link target focusable
        for group in ("Greeting", "Order", "Payment", "Problems"):
            self.assertIn(group, html)
        self.assertGreaterEqual(html.count('class="phrase"'), 12)
        self.assertIn("Nothing is sent until you press", html)
        self.assertIn("Try it in 10 seconds", html)
        self.assertIn("private to this browser session", html)
        self.assertIn("X-CounterBridge-Session", js)
        self.assertNotIn("error-live", html + js)  # no double announce


class TestJudgeTestClip(unittest.TestCase):
    """2026-12-26: a judge with no camera/ASL must still be able to try
    sign -> text. The labelled dummy clip ships in static/, is served
    from the allowlist, and loading it spends no credit (only the
    explicit Translate press calls the API)."""

    def test_labelled_test_clip_ships_and_is_served(self):
        root = Path(__file__).resolve().parent.parent
        clip = root / "static" / "test-clip.mp4"
        self.assertTrue(clip.is_file())
        data = clip.read_bytes()
        self.assertEqual(data[4:8], b"ftyp")  # real MP4, not a stub
        self.assertLess(len(data), 1024 * 1024)  # stays repo-light
        html = (root / "static" / "index.html").read_text()
        js = (root / "static" / "app.js").read_text()
        self.assertIn("Use labelled test clip", html)
        self.assertIn("not a human signer", html)  # honest label in UI
        self.assertIn('fetch("/test-clip.mp4")', js)
        self.assertNotIn("/api/translate", js.split("test-clip-btn")[1]
                         .split("/* ---------- translate")[0])
        import server
        self.assertEqual(server.STATIC_FILES["/test-clip.mp4"],
                         ("test-clip.mp4", "video/mp4"))


class TestDemoFilmingPack(unittest.TestCase):
    """Dry-run lock (2026-12-25): every click the filming pack tells
    the user to make must exist, verbatim, on the live page, and the
    caption SRT must carry exactly the pack's narration in short,
    shiftable cues. A renamed button or phrase fails here, before
    filming day, not during the take."""

    def test_filming_pack_matches_live_ui_and_srt(self):
        import re
        root = Path(__file__).resolve().parent.parent
        pack = (root / "DEMO_FILMING_PACK.md").read_text()
        html = (root / "static" / "index.html").read_text()
        script = (root / "DEMO_SCRIPT.md").read_text()
        self.assertIn("Superseded for filming", script)
        labels = [
            "Try it in 10 seconds — no camera needed", "Large text",
            "Clear conversation", "Upload video", "💊 Pharmacy",
            "Translate my signing", "Customer said", "✓ That's right",
            "✗ Not right — sign again", "Captions (timed text)",
            "Please wait here. I will check for you.", "Sign my reply",
            "Conversation",
        ]
        for label in labels:
            self.assertIn(label, html, f"pack label missing from UI: {label}")
            self.assertIn(label, pack, f"UI label missing from pack: {label}")
        # executable-take guards found in the dry run
        for phrase in ("incognito/private window",
                       "do not press `Translate my signing`",
                       "press play on the clip preview",
                       "didn't\n   autoplay",
                       "Scroll back to the top"):
            self.assertIn(phrase, pack)
        narration = re.findall(r"NARRATION: (.+)", pack)
        self.assertEqual(len(narration), 6)
        srt = (root / "DEMO_CAPTIONS.srt").read_text()
        cues = re.findall(
            r"(\d\d):(\d\d):(\d\d),(\d+) --> "
            r"(\d\d):(\d\d):(\d\d),(\d+)\n(.+)", srt)
        self.assertGreaterEqual(len(cues), 12)
        spoken, prev_end = [], 0.0
        for c in cues:
            start = int(c[0]) * 3600 + int(c[1]) * 60 + int(c[2]) \
                + int(c[3]) / 1000
            end = int(c[4]) * 3600 + int(c[5]) * 60 + int(c[6]) \
                + int(c[7]) / 1000
            self.assertGreaterEqual(start, prev_end)  # no overlap
            self.assertLessEqual(end - start, 8.0)    # shiftable cue
            self.assertLessEqual(len(c[8].split()), 12)
            spoken.append(c[8])
            prev_end = end
        self.assertLessEqual(prev_end, 165.0)  # inside the 2:45 target
        norm = lambda s: re.sub(r"\s+", " ", s).strip()
        self.assertEqual(norm(" ".join(spoken)), norm(" ".join(narration)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
