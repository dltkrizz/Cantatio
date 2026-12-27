"""Automated verification tests for Cantatio's GPU Web UI backend."""
import json
from pathlib import Path
import tempfile
import time
import unittest
import urllib.request
import xml.etree.ElementTree as ET

import cantatio_web


class TestCantatioWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._orig_library = cantatio_web.LIBRARY_PATH
        cls._tmp = tempfile.TemporaryDirectory()
        cantatio_web.LIBRARY_PATH = Path(cls._tmp.name) / "library.json"
        cls.server, cls.state, cls.port = cantatio_web.start_server(0)
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.state.shutdown()
        cls.server.shutdown()
        cls.server.server_close()
        cantatio_web.LIBRARY_PATH = cls._orig_library
        cls._tmp.cleanup()

    def _get(self, path):
        with urllib.request.urlopen(f"{self.base}{path}", timeout=10) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()

    def _post_json(self, path, payload):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_static_files_and_fonts_served(self):
        for route, expected_mime in (
            ("/", "text/html"),
            ("/styles.css", "text/css"),
            ("/app.js", "javascript"),
            ("/falling.js", "javascript"),
            ("/assets/fonts/Gakys.ttf", ""),
            ("/assets/ui-fonts/RobotoSlab-Regular.ttf", ""),
        ):
            status, ctype, body = self._get(route)
            self.assertEqual(status, 200, route)
            self.assertGreater(len(body), 100, route)
            if expected_mime:
                self.assertIn(expected_mime, ctype.lower(), route)

    def test_bootstrap_and_devices(self):
        status, _, body = self._get("/api/bootstrap")
        self.assertEqual(status, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertIn("settings", data)
        self.assertIn("themes", data)
        self.assertIn("id", data["languages"])
        self.assertIn("library", data)

        status, _, dev_body = self._get("/api/devices?input_type=midi")
        self.assertEqual(status, 200)
        self.assertIn("devices", json.loads(dev_body.decode("utf-8")))

    def test_open_sample_score_returns_vector_svg_fast(self):
        sample = Path(__file__).with_name("score.musicxml")
        t0 = time.monotonic()
        status, res = self._post_json("/api/score/open", {"path": str(sample)})
        elapsed_ms = (time.monotonic() - t0) * 1000
        self.assertEqual(status, 200)
        self.assertFalse(res.get("async"))
        sheet = res["sheet"]
        self.assertIn("<svg", sheet["pages"][0]["svg"])
        self.assertEqual(sheet["note_count"], 4)
        self.assertGreater(len(sheet["practice"]["notes"]), 0)

        t1 = time.monotonic()
        status2, _ = self._post_json("/api/score/open", {"path": str(sample)})
        cached_ms = (time.monotonic() - t1) * 1000
        self.assertEqual(status2, 200)
        print(f"[perf] Vector SVG load: {elapsed_ms:.1f} ms | Cached reload: {cached_ms:.1f} ms")

    def test_compose_engrave_musicxml_to_svg(self):
        notes = [[60, 0.0, 0.5], [64, 0.5, 1.0], [67, 1.0, 1.5], [72, 1.5, 2.0]]
        status, res = self._post_json("/api/compose/engrave", {"notes": notes, "bpm": 120, "title": "Test Melody"})
        self.assertEqual(status, 200)
        sheet = res["sheet"]
        self.assertEqual(sheet["title"], "Test Melody")
        self.assertIn("<svg", sheet["pages"][0]["svg"])
        self.assertEqual(sheet["note_count"], 4)

    def test_compose_download_matches_engraved_two_hand_take(self):
        payload = {"notes": [[48, 0, .002], [60, 0, .101], [59, .077, .102]], "bpm": 300}
        _, res = self._post_json("/api/compose/engrave", payload)
        sheet = res["sheet"]
        self.assertEqual(sheet["practice"]["notes"], [[0, .25, 48], [0, .5, 60], [.5, .25, 59]])
        positions = {p[4]: p[2] for p in sheet["pages"][0]["note_positions"]}
        self.assertGreater(positions[48], positions[60])
        request = urllib.request.Request(
            f"{self.base}/api/compose/download", data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            xml = response.read()
        self.assertEqual(xml, Path(sheet["score_file"]).read_bytes())
        root = ET.fromstring(xml)
        self.assertEqual([n.findtext("staff") for n in root.findall("part/measure/note[pitch]")],
                         ["1", "2", "2"])

    def test_compose_engraves_no_rests_over_held_notes(self):
        notes = [[60, 0, 2], [64, .25, .75], [67, .5, 1], [48, 0, 1]]
        _, res = self._post_json("/api/compose/engrave", {"notes": notes, "bpm": 120})
        sheet = res["sheet"]
        svg = ET.fromstring(sheet["pages"][0]["svg"])
        rests = [e for e in svg.iter() if e.get("class") in {"rest", "mRest"}]
        self.assertEqual(len(rests), 1)  # Only the final two beats on the bass staff.
        self.assertEqual(sheet["practice"]["notes"], [[0, 2, 48], [0, 4, 60], [.5, 1, 64], [1, 1, 67]])

    def test_practice_mode_computer_keyboard_flow(self):
        sample = Path(__file__).with_name("score.musicxml")
        q = self.state.broker.subscribe()
        try:
            status, _ = self._post_json("/api/match/start", {
                "score_file": str(sample),
                "input_type": "midi",
                "device": "Computer keyboard",
                "play_sound": False,
            })
            self.assertEqual(status, 200)
            seen_listening = False
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline and not seen_listening:
                try:
                    if "Listening to computer keyboard" in q.get(timeout=0.1).decode("utf-8"):
                        seen_listening = True
                except Exception:
                    pass
            self.assertTrue(seen_listening)

            self._post_json("/api/match/key", {"type": "note_on", "note": 60, "velocity": 80})
            self._post_json("/api/match/key", {"type": "note_off", "note": 60, "velocity": 0})
            seen_quarter = False
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and not seen_quarter:
                try:
                    if '"kind":"quarter"' in q.get(timeout=0.1).decode("utf-8"):
                        seen_quarter = True
                except Exception:
                    pass
            self.assertTrue(seen_quarter)
        finally:
            self._post_json("/api/match/stop", {})
            self.state.broker.unsubscribe(q)

    def test_keepalive_heartbeat_does_not_corrupt_next_post(self):
        import http.client
        sample = Path(__file__).with_name("score.musicxml")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", "/api/heartbeat", body="{}", headers={"Content-Type": "application/json"})
            r1 = conn.getresponse()
            self.assertEqual(r1.status, 200)
            self.assertEqual(json.loads(r1.read().decode("utf-8")), {"ok": True})

            payload = json.dumps({"path": str(sample)})
            conn.request("POST", "/api/score/open", body=payload, headers={"Content-Type": "application/json"})
            r2 = conn.getresponse()
            self.assertEqual(r2.status, 200)
            data = json.loads(r2.read().decode("utf-8"))
            self.assertIn("sheet", data)
        finally:
            conn.close()

    def test_pwa_manifest_icons_qr_and_mobile_server(self):
        # PWA manifest, Service Worker & generated PNG icons
        status, ctype, body = self._get("/manifest.json")
        self.assertEqual(status, 200)
        self.assertIn("manifest+json", ctype.lower())
        manifest = json.loads(body.decode("utf-8"))
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["short_name"], "Cantatio")

        sw_status, sw_ctype, sw_body = self._get("/sw.js")
        self.assertEqual(sw_status, 200)
        self.assertIn("javascript", sw_ctype.lower())
        self.assertIn(b"cantatio-shell", sw_body)

        for icon_route in ("/assets/icon-192.png", "/assets/icon-512.png"):
            st_code, _, png_bytes = self._get(icon_route)
            self.assertEqual(st_code, 200)
            self.assertTrue(png_bytes.startswith(b"\x89PNG"))

        # Start LAN mobile server & verify valid QR SVG
        st_code, res = self._post_json("/api/mobile/start", {"port": 0})
        self.assertEqual(st_code, 200)
        self.assertTrue(res["active"])
        self.assertTrue(res["url"].startswith("http://"))
        self.assertIn("<svg", res["qr_svg"])
        self.assertIn("<path", res["qr_svg"])

        # Stop LAN mobile server cleanly
        st_code2, res2 = self._post_json("/api/mobile/stop", {})
        self.assertEqual(st_code2, 200)
        self.assertFalse(res2["active"])

    def test_mobile_musicxml_download(self):
        sample = Path(__file__).with_name("score.musicxml")
        self._post_json("/api/score/open", {"path": str(sample)})
        status, _, body = self._get("/api/score/download")
        self.assertEqual(status, 200)
        self.assertIn(b"<score-partwise", body)

    def test_thumbnail_endpoint(self):
        sample = Path(__file__).with_name("score.musicxml")
        status, ctype, body = self._get(f"/api/thumbnail?path={sample}")
        self.assertEqual(status, 200)
        self.assertIn("image/png", ctype)
        self.assertTrue(body.startswith(b"\x89PNG"))

    def test_compose_live_notation_and_pause_ui(self):
        status, _, html = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn(b'id="btnComposeRecord"', html)
        self.assertIn(b'id="btnComposePause"', html)
        status, _, js = self._get("/app.js")
        self.assertEqual(status, 200)
        self.assertIn(b"function pauseComposeRecording()", js)
        self.assertIn(b"function resumeComposeRecording()", js)
        self.assertIn(b"function buildLiveNoteGroup(", js)
        self.assertIn(b"function buildLiveGrandStaffSvg(", js)

    def test_score_input_rejects_pdf_and_images_for_now(self):
        status, _, html = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn(b'accept=".mxl,.musicxml,.xml"', html)
        self.assertNotIn(b"PDF, PNG, JPG", html)

        for fname, raw in (("sample.pdf", b"%PDF-1.4\n"), ("sample.png", b"\x89PNG\r\n\x1a\n")):
            fake = Path(self.state.temp_dir) / fname
            fake.write_bytes(raw)
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._post_json("/api/score/open", {"path": str(fake)})
            self.assertEqual(ctx.exception.code, 400)
            body = json.loads(ctx.exception.read().decode("utf-8"))
            self.assertIn("MusicXML", body.get("error", ""))


if __name__ == "__main__":
    unittest.main()
