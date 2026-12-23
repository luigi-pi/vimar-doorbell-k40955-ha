"""Play audio to the outdoor unit of the Vimar K40955 (no Home Assistant imports: runs and tests on its own).

The monitor already has an RTSP talk-back endpoint (vimaraudio, port 8554, track 1 = "HA microphone -> outdoor
speaker", PCMA/8000, RTP over the RTSP TCP connection). This file is a tiny RTSP client for exactly that endpoint:

    DESCRIBE, SETUP track 0 (door microphone, only drained), SETUP track 1 (talk-back), PLAY, send PCMA, TEARDOWN

Everything heavy (text-to-speech, any audio format, volume) is done before, by ffmpeg in Home Assistant:
`to_pcma()` turns any audio into raw A-law, 8000 Hz, mono. The monitor program is not changed.

What the monitor needs (see on-device/vimaraudio/vimaraudio.c):
  * the call audio must be on (the bridge does that for "answer_remote"; the service in __init__.py sends it);
  * track 0 must be set up as well, or PLAY is refused with 455;
  * only ONE RTSP connection at a time, the newest wins: do not run this while go2rtc has the door stream open;
  * the speaker needs 0.2 - 3 s after PLAY before it takes audio (first chunks are dropped), hence the lead-in silence;
  * audio must arrive in real time (chunks without a free slot are dropped, not queued).

Command line, for testing without Home Assistant (the call audio must already be on):
    python3 talk.py <monitor_ip> <audio file> [--lead 2.0] [--volume 1.0] [--debug]
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import random
import re
import shutil
import struct
from collections.abc import Callable
from urllib.parse import urlsplit

_LOGGER = logging.getLogger(__name__)

DEFAULT_PORT = 8554
PATH = "k40955"
FRAME_MS = 20
FRAME_BYTES = 8 * FRAME_MS          # PCMA/8000: 8 bytes per ms
SILENCE = 0xD5                      # A-law code of 0
MAX_SECONDS = 100                   # the bridge ends a remote call after 120 s


class TalkError(Exception):
    """Something went wrong; the text says what and is meant to be read by the user."""


def validate_media(media: str, allowed_path: Callable[[str], bool], allowed_url: Callable[[str], bool]) -> str:
    """Return `media` if the service may hand it to ffmpeg, else raise TalkError.

    ffmpeg opens whatever it is given, and not only files: `concat:`, `subfile`, `pipe:`, `tcp://` and playlist
    entries are all "inputs". So the service accepts exactly two shapes and nothing else:
      * an absolute file path that Home Assistant allows (allowlist_external_dirs), or
      * an http(s) URL that Home Assistant allows (allowlist_external_urls).
    `allowed_path` and `allowed_url` are hass.config.is_allowed_path / is_allowed_external_url.
    """
    media = media.strip()
    if not media or any(c in media for c in "\x00\r\n"):
        raise TalkError("media is empty or contains control characters")
    if "://" in media:
        parts = urlsplit(media)
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
            raise TalkError("media URLs must be http:// or https:// (use a plain path for a file)")
        if not allowed_url(media):
            raise TalkError(f"{media} is not allowed: add its address to allowlist_external_urls "
                            "(homeassistant: in configuration.yaml)")
        return media
    if media.startswith("/"):
        if not allowed_path(media):
            raise TalkError(f"{media} is not allowed: add its folder to allowlist_external_dirs")
        return media
    raise TalkError("media must be an absolute file path or an http(s) URL")


def validate_host(call_host: str | None, configured: str | None) -> str:
    """The monitor address to talk to. The IP set in the integration options always wins: a call may not send the
    RTSP client to any other machine. Without a configured IP the call must name a private LAN IPv4/IPv6 address
    (not a hostname, not loopback/link-local/multicast/unspecified)."""
    call_host = (call_host or "").strip()
    configured = (configured or "").strip()
    if configured:
        if call_host and call_host != configured:
            raise TalkError(f"host {call_host} differs from the monitor IP set in the integration options")
        return configured
    if not call_host:
        raise TalkError("set the monitor IP (integration options or field host)")
    try:
        ip = ipaddress.ip_address(call_host)
    except ValueError:
        raise TalkError("host must be an IP address (or set the monitor IP in the integration options)") from None
    if not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        raise TalkError(f"host {call_host} is not a private LAN address")
    return call_host


def _protocol_whitelist(source: str | bytes) -> str:
    """The ffmpeg protocols an input may use, and only those: a playlist or container must not be able to open
    anything else (a local playlist must not fetch URLs, a remote one must not read local files, nothing opens
    sockets or pipes it was not asked for)."""
    if isinstance(source, bytes):
        return "pipe"
    if source.lower().startswith(("http://", "https://")):
        return "http,https,tcp,tls,crypto"
    return "file,crypto"


async def to_pcma(source: str | bytes, volume: float = 1.0, ffmpeg: str | None = None) -> bytes:
    """Convert any audio (a file path, a URL, or the bytes of a file) to raw A-law 8 kHz mono with ffmpeg."""
    binary = ffmpeg or shutil.which("ffmpeg")
    if not binary:
        raise TalkError("ffmpeg not found: install it or pass its path")
    cmd = [binary, "-nostdin" if isinstance(source, str) else "-hide_banner", "-loglevel", "error",
           "-protocol_whitelist", _protocol_whitelist(source),
           "-i", source if isinstance(source, str) else "pipe:0",
           "-vn", "-ac", "1", "-ar", "8000"]
    if volume != 1.0:
        cmd += ["-af", f"volume={volume}"]
    cmd += ["-f", "alaw", "pipe:1"]
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdin=asyncio.subprocess.PIPE if isinstance(source, bytes) else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await proc.communicate(source if isinstance(source, bytes) else None)
    if proc.returncode != 0 or not out:
        raise TalkError("ffmpeg could not convert the audio: " + (err.decode(errors="replace").strip() or "no output"))
    return out


class _Rtsp:
    """The few RTSP requests the monitor understands. Interleaved '$' frames are skipped while waiting."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, url: str) -> None:
        self.r, self.w, self.url = reader, writer, url
        self.cseq = 0
        self.session = ""

    async def _read_response(self) -> tuple[int, dict[str, str], bytes]:
        while True:
            first = await self.r.readexactly(1)
            if first == b"$":                                  # door audio / idle silence: not for us
                _, n = struct.unpack(">BH", await self.r.readexactly(3))
                await self.r.readexactly(n)
                continue
            head = first + await self.r.readuntil(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            m = re.match(r"RTSP/1\.0 (\d+)", lines[0])
            if not m:
                raise TalkError(f"unexpected answer from the monitor: {lines[0]!r}")
            hdr = {k.strip().lower(): v.strip() for k, _, v in (ln.partition(":") for ln in lines[1:] if ":" in ln)}
            body = await self.r.readexactly(int(hdr.get("content-length", "0")))
            return int(m.group(1)), hdr, body

    async def request(self, method: str, url: str, extra: str = "") -> dict[str, str]:
        self.cseq += 1
        sess = f"Session: {self.session}\r\n" if self.session else ""
        self.w.write(f"{method} {url} RTSP/1.0\r\nCSeq: {self.cseq}\r\n{sess}{extra}\r\n".encode())
        await self.w.drain()
        code, hdr, _ = await asyncio.wait_for(self._read_response(), 5)
        _LOGGER.debug("RTSP %s %s -> %s", method, url.rsplit("/", 1)[-1], code)
        if code != 200:
            raise TalkError(f"the monitor refused {method} with {code}"
                            + (" (the media helper did not accept it: see /tmp/vb/audio.log on the monitor)" if code in (455, 461) else ""))
        if "session" in hdr:
            self.session = hdr["session"].split(";")[0]
        return hdr


async def play(host: str, pcma: bytes, port: int = DEFAULT_PORT, lead_in: float = 2.0, tail: float = 0.6) -> float:
    """Send A-law audio to the outdoor speaker in real time. Returns the seconds of audio played.

    The call audio must already be on. Raises TalkError with a readable reason.
    """
    seconds = len(pcma) / 8000
    if seconds > MAX_SECONDS:
        raise TalkError(f"audio is {seconds:.0f} s long, the limit is {MAX_SECONDS} s")
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
    except (OSError, asyncio.TimeoutError) as err:
        raise TalkError(f"cannot connect to the monitor audio helper {host}:{port} ({err}); "
                        "is vimaraudio running? (docs/03)") from err
    base = f"rtsp://{host}:{port}/{PATH}"
    tcp = "Transport: RTP/AVP/TCP;unicast;interleaved={}-{}\r\n"
    rtsp = _Rtsp(reader, writer, base)
    drain: asyncio.Task | None = None
    try:
        try:
            await rtsp.request("DESCRIBE", base, "Accept: application/sdp\r\n")
            await rtsp.request("SETUP", base + "/trackID=0", tcp.format(0, 1))
            await rtsp.request("SETUP", base + "/trackID=1", tcp.format(2, 3))
            await rtsp.request("PLAY", base, "Range: npt=0.000-\r\n")
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError) as err:
            raise TalkError(f"the monitor audio helper did not answer the RTSP handshake ({err!r})") from err

        async def _drain() -> None:        # door audio comes back on channel 0: read it so the monitor never blocks
            try:
                while await reader.read(65536):
                    pass
            except (OSError, asyncio.CancelledError):
                pass
        drain = asyncio.create_task(_drain())

        ssrc, seq, ts = random.getrandbits(32) | 1, random.getrandbits(16), random.getrandbits(32)
        lead = bytes([SILENCE]) * int(lead_in * 8000)
        data = lead + pcma + bytes([SILENCE]) * int(tail * 8000)
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        _LOGGER.debug("sending %.1f s (%.1f s lead-in, %.1f s audio)", len(data) / 8000, lead_in, seconds)
        for i in range(0, len(data), FRAME_BYTES):
            chunk = data[i:i + FRAME_BYTES]
            pkt = struct.pack(">BBHII", 0x80, 8, seq & 0xFFFF, ts & 0xFFFFFFFF, ssrc) + chunk
            writer.write(b"$\x02" + struct.pack(">H", len(pkt)) + pkt)
            seq += 1
            ts += len(chunk)
            await writer.drain()
            await asyncio.sleep(max(0.0, t0 + (i // FRAME_BYTES + 1) * FRAME_MS / 1000 - loop.time()))
            if drain.done():
                raise TalkError("the monitor closed the connection while playing (call ended or another client took over)")
        drain.cancel()                      # one reader at a time: the TEARDOWN answer is read below
        await asyncio.gather(drain, return_exceptions=True)
        try:
            await rtsp.request("TEARDOWN", base)
        except (TalkError, asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError):
            pass
        return seconds
    finally:
        if drain:
            drain.cancel()
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description="Play an audio file to the K40955 outdoor speaker (call audio must be on).")
    ap.add_argument("host")
    ap.add_argument("audio", help="file path or URL")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--lead", type=float, default=2.0, help="seconds of silence first (speaker start-up)")
    ap.add_argument("--volume", type=float, default=1.0)
    ap.add_argument("--debug", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.debug else logging.INFO, format="%(asctime)s %(message)s")

    async def run() -> None:
        pcma = await to_pcma(a.audio if "://" in a.audio else os.path.abspath(a.audio), a.volume)
        print(f"played {await play(a.host, pcma, a.port, a.lead):.1f} s")
    try:
        asyncio.run(run())
    except TalkError as err:
        raise SystemExit(f"error: {err}")


if __name__ == "__main__":
    main()
