"""Offline test of custom_components/vimar_k40955/talk.py against a mock of the monitor's RTSP helper (vimaraudio).

The mock follows process_rtsp_request()/receive_backchannel() of on-device/vimaraudio/vimaraudio.c: TCP interleaved
only, PLAY refused (455) unless track 0 was set up, door audio / idle silence sent to the client on channel 0,
talk-back accepted on channel 2 as RTP version 2, payload type 8.

    python3 -m unittest tests.test_talk_mock -v      (needs ffmpeg)
"""
import asyncio
import importlib.util
import pathlib
import struct
import unittest

spec = importlib.util.spec_from_file_location("talk", pathlib.Path(__file__).parents[1] / "custom_components/vimar_k40955/talk.py")
talk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(talk)


class MockMonitor:
    def __init__(self):
        self.setup = set()
        self.playing = False
        self.rtp = []           # (seq, ts, payload) received on channel 2
        self.bad = []           # anything that vimaraudio would ignore
        self.methods = []
        self.closed = asyncio.Event()

    async def handle(self, r, w):
        async def noise():      # door audio frames on channel 0, like the real helper during a call
            while True:
                w.write(b"$\x00" + struct.pack(">H", 172) + bytes(12) + b"\xd5" * 160)
                await asyncio.sleep(0.03)
        task = None
        try:
            while True:
                first = await r.readexactly(1)
                if first == b"$":
                    ch, n = struct.unpack(">BH", await r.readexactly(3))
                    pkt = await r.readexactly(n)
                    if ch != 2 or len(pkt) < 12 or pkt[0] >> 6 != 2 or (pkt[1] & 0x7F) != 8 or not self.playing:
                        self.bad.append((ch, pkt[:2]))
                    else:
                        self.rtp.append((struct.unpack(">H", pkt[2:4])[0], struct.unpack(">I", pkt[4:8])[0], pkt[12:]))
                    continue
                head = (first + await r.readuntil(b"\r\n\r\n")).decode()
                method, url = head.split()[:2]
                cseq = [l for l in head.split("\r\n") if l.lower().startswith("cseq")][0].split(":")[1].strip()
                self.methods.append(method)
                code, extra, body = "200 OK", "", b""
                if method == "DESCRIBE":
                    body = b"v=0\r\nm=audio 0 RTP/AVP 8\r\na=recvonly\r\na=control:trackID=0\r\nm=audio 0 RTP/AVP 8\r\na=sendonly\r\na=control:trackID=1\r\n"
                    extra = "Content-Type: application/sdp\r\n"
                elif method == "SETUP":
                    if "RTP/AVP/TCP" not in head or "trackID=" not in url:
                        code = "461 Unsupported Transport"
                    else:
                        self.setup.add(url[-1])
                        extra = "Session: 0000ABCD\r\n"
                elif method == "PLAY":
                    if "0" not in self.setup:
                        code = "455 Method Not Valid in This State"
                    else:
                        self.playing = True
                        task = asyncio.create_task(noise())
                elif method == "TEARDOWN":
                    self.playing = False
                w.write(f"RTSP/1.0 {code}\r\nCSeq: {cseq}\r\n{extra}Content-Length: {len(body)}\r\n\r\n".encode() + body)
                await w.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            if task:
                task.cancel()
            self.closed.set()
            w.close()


class TalkTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import tempfile
        self.wav = tempfile.mktemp(suffix='.wav')
        self.mon = MockMonitor()
        self.srv = await asyncio.start_server(self.mon.handle, "127.0.0.1", 0)
        self.port = self.srv.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        self.srv.close()
        await self.srv.wait_closed()

    async def test_converts_and_plays_in_real_time(self):
        # 1 s of 440 Hz tone through the real conversion path (ffmpeg lavfi source)
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-ar", "22050", "-y", self.wav)
        await proc.wait()
        pcma = await talk.to_pcma(self.wav)
        self.assertAlmostEqual(len(pcma), 8000, delta=200)
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        played = await talk.play("127.0.0.1", pcma, self.port, lead_in=0.4, tail=0.2)
        took = loop.time() - t0
        self.assertAlmostEqual(took, 0.4 + len(pcma) / 8000 + 0.2, delta=0.25)       # paced, not burst
        self.assertEqual(self.mon.methods[:5], ["DESCRIBE", "SETUP", "SETUP", "PLAY"] + [self.mon.methods[4]])
        self.assertEqual(self.mon.setup, {"0", "1"})
        self.assertEqual(self.mon.bad, [])
        got = b"".join(p for _, _, p in self.mon.rtp)
        lead = int(0.4 * 8000)
        self.assertEqual(got[lead:lead + len(pcma)], pcma)                            # audio arrives intact after the lead-in
        self.assertTrue(set(got[:lead]) <= {0xD5})
        seqs = [s for s, _, _ in self.mon.rtp]
        self.assertEqual([(b - a) & 0xFFFF for a, b in zip(seqs, seqs[1:])], [1] * (len(seqs) - 1))
        tss = [t for _, t, _ in self.mon.rtp]
        self.assertTrue(all((b - a) & 0xFFFFFFFF == 160 for a, b in zip(tss, tss[1:])))
        self.assertIn("TEARDOWN", self.mon.methods)
        await asyncio.wait_for(self.mon.closed.wait(), 2)

    async def test_refused_play_has_a_readable_reason(self):
        orig = talk._Rtsp.request

        async def skip_track0(self, method, url, extra=""):    # a client that forgets track 0 gets 455, as on the monitor
            if method == "SETUP" and url.endswith("trackID=0"):
                return {}
            return await orig(self, method, url, extra)
        talk._Rtsp.request = skip_track0
        try:
            with self.assertRaises(talk.TalkError) as e:
                await talk.play("127.0.0.1", b"\xd5" * 160, self.port, lead_in=0)
        finally:
            talk._Rtsp.request = orig
        self.assertIn("455", str(e.exception))

    async def test_nothing_listening(self):
        with self.assertRaises(talk.TalkError) as e:
            await talk.play("127.0.0.1", b"\xd5" * 160, 9, lead_in=0)
        self.assertIn("vimaraudio", str(e.exception))

    async def test_too_long(self):
        with self.assertRaises(talk.TalkError):
            await talk.play("127.0.0.1", b"\xd5" * (8000 * 101), self.port)


if __name__ == "__main__":
    unittest.main()
