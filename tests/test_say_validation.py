"""Offline tests of the input checks of vimar_k40955.say (custom_components/vimar_k40955/talk.py).

    python3 -m unittest tests.test_say_validation -v      (the ffmpeg tests need ffmpeg and are skipped without it)
"""
import asyncio
import http.server
import importlib.util
import pathlib
import shutil
import tempfile
import threading
import unittest
import wave

spec = importlib.util.spec_from_file_location("talk", pathlib.Path(__file__).parents[1] / "custom_components/vimar_k40955/talk.py")
talk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(talk)

ALLOW_DIR = "/config/www/"
ALLOW_URL = "http://homeassistant.local:8123/local/"


def path_ok(p):
    return p.startswith(ALLOW_DIR) and ".." not in p


def url_ok(u):
    return u.startswith(ALLOW_URL)


def media(m):
    return talk.validate_media(m, path_ok, url_ok)


class ValidateMedia(unittest.TestCase):
    def test_allowed_path_and_url(self):
        self.assertEqual(media("/config/www/gong.mp3"), "/config/www/gong.mp3")
        self.assertEqual(media("  /config/www/gong.mp3 "), "/config/www/gong.mp3")
        self.assertEqual(media(ALLOW_URL + "gong.mp3"), ALLOW_URL + "gong.mp3")

    def test_path_outside_allowlist(self):
        for m in ("/etc/passwd", "/config/secrets.yaml", "/config/www/../secrets.yaml"):
            with self.assertRaises(talk.TalkError, msg=m):
                media(m)

    def test_url_outside_allowlist(self):
        for m in ("http://169.254.169.254/latest/meta-data/", "http://127.0.0.1:8123/api/", "https://example.org/a.mp3",
                  "http://homeassistant.local:8123/api/states"):
            with self.assertRaises(talk.TalkError, msg=m):
                media(m)

    def test_other_ffmpeg_inputs_are_refused(self):
        # none of these is a path or an http(s) URL: ffmpeg would still open every one of them
        for m in ("concat:/config/www/a.mp3|/etc/passwd", "subfile,,start,0,end,0,,:/etc/passwd", "pipe:0", "pipe:",
                  "tcp://10.0.0.5:22", "rtsp://10.0.0.5/x", "file:///etc/passwd", "ftp://10.0.0.5/x", "data:audio/wav;base64,AAAA",
                  "gong.mp3", "../etc/passwd", "-f lavfi", "lavfi", "udp://224.0.0.1:1234", "http:///nohost",
                  "FILE:///etc/passwd", "gopher://10.0.0.5/"):
            with self.assertRaises(talk.TalkError, msg=m):
                media(m)

    def test_empty_and_control_characters(self):
        for m in ("", "   ", "/config/www/a.mp3\nfile '/etc/passwd'", "/config/www/a\x00.mp3", "http://homeassistant.local:8123/local/a\r\nb"):
            with self.assertRaises(talk.TalkError, msg=repr(m)):
                media(m)


class ValidateHost(unittest.TestCase):
    def test_configured_host_wins(self):
        self.assertEqual(talk.validate_host(None, "192.168.1.50"), "192.168.1.50")
        self.assertEqual(talk.validate_host("", "monitor.lan"), "monitor.lan")
        self.assertEqual(talk.validate_host("192.168.1.50", "192.168.1.50"), "192.168.1.50")

    def test_call_cannot_redirect_a_configured_host(self):
        for h in ("192.168.1.99", "10.0.0.1", "8.8.8.8", "example.org"):
            with self.assertRaises(talk.TalkError, msg=h):
                talk.validate_host(h, "192.168.1.50")

    def test_call_host_without_configuration(self):
        self.assertEqual(talk.validate_host("192.168.1.50", ""), "192.168.1.50")
        self.assertEqual(talk.validate_host("10.1.2.3", None), "10.1.2.3")
        self.assertEqual(talk.validate_host("fd00::5", None), "fd00::5")

    def test_call_host_must_be_a_private_ip(self):
        for h in ("", "8.8.8.8", "1.1.1.1", "example.org", "localhost", "127.0.0.1", "::1", "169.254.169.254",
                  "0.0.0.0", "224.0.0.1", "192.168.1.50:8554", "192.168.1.50/24", "2001:4860:4860::8888"):
            with self.assertRaises(talk.TalkError, msg=h):
                talk.validate_host(h, None)


class Whitelist(unittest.TestCase):
    def test_per_source_type(self):
        self.assertEqual(talk._protocol_whitelist(b"RIFF"), "pipe")
        self.assertEqual(talk._protocol_whitelist("/config/www/a.mp3"), "file,crypto")
        self.assertEqual(talk._protocol_whitelist("HTTPS://h/a.mp3"), "http,https,tcp,tls,crypto")
        for src in (b"x", "/a", "http://h/a"):
            wl = talk._protocol_whitelist(src).split(",")
            self.assertNotIn("concat", wl)
            self.assertNotIn("subfile", wl)
            if isinstance(src, bytes) or src.startswith("/"):
                self.assertNotIn("http", wl)
                self.assertNotIn("tcp", wl)
            else:
                self.assertNotIn("file", wl)


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
class FfmpegWhitelist(unittest.TestCase):
    """The real ffmpeg: normal audio still converts, and a playlist cannot reach beyond its own kind of source."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.wav = self.tmp / "tone.wav"
        with wave.open(str(self.wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x10\x20" * 4000)             # 0.5 s

    def run_async(self, coro):
        return asyncio.run(coro)

    def serve(self):
        hits = []
        tmp = self.tmp

        class H(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **k):
                super().__init__(*a, directory=str(tmp), **k)

            def do_GET(self):
                hits.append(self.path)
                super().do_GET()

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv.server_address[1], hits

    def test_plain_conversions_still_work(self):
        out = self.run_async(talk.to_pcma(str(self.wav)))
        self.assertEqual(len(out), 4000)
        out = self.run_async(talk.to_pcma(self.wav.read_bytes()))
        self.assertEqual(len(out), 4000)
        port, hits = self.serve()
        out = self.run_async(talk.to_pcma(f"http://127.0.0.1:{port}/tone.wav"))
        self.assertEqual(len(out), 4000)
        self.assertEqual(hits, ["/tone.wav"])

    def test_local_playlist_cannot_fetch_urls(self):
        port, hits = self.serve()
        (self.tmp / "evil.m3u8").write_text(
            f"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nhttp://127.0.0.1:{port}/tone.wav\n#EXT-X-ENDLIST\n")
        with self.assertRaises(talk.TalkError):
            self.run_async(talk.to_pcma(str(self.tmp / "evil.m3u8")))
        self.assertEqual(hits, [], "a local playlist reached out to a URL")

    def test_remote_playlist_cannot_read_local_files(self):
        port, hits = self.serve()
        secret = self.tmp / "secret.wav"
        secret.write_bytes(self.wav.read_bytes())
        (self.tmp / "evil2.m3u8").write_text(
            f"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nfile://{secret}\n#EXT-X-ENDLIST\n")
        with self.assertRaises(talk.TalkError):
            self.run_async(talk.to_pcma(f"http://127.0.0.1:{port}/evil2.m3u8"))

    def test_concat_input_is_not_available_to_ffmpeg(self):
        # even if a caller skipped validate_media(): the protocol is not on the whitelist
        with self.assertRaises(talk.TalkError):
            self.run_async(talk.to_pcma(f"concat:{self.wav}|{self.wav}"))


if __name__ == "__main__":
    unittest.main()
