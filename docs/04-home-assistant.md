# 4 — Home Assistant

Replace `<MONITOR_IP>` with the monitor's address and `<HA_IP>` with your Home Assistant address
throughout.

**Copying files to Home Assistant.** Several steps say "copy a file to `/config/…`". The easiest ways:

- the **Samba share** add‑on: the folder appears in Windows Explorer as `\\<HA_IP>\config`
  (Linux file managers: `smb://<HA_IP>/config`);
- or the **File editor** / **Studio Code Server** add‑on, which can upload files.

The files to copy are in the kit's `home-assistant` folder.

## 4.1 Integrations you need

- **MQTT** — set up in [step 3.1](03-on-device.md#31-prepare-mqtt-in-home-assistant). The bridge
  announces itself, so the ring event, the call‑state sensor and the gate/answer buttons appear by
  themselves once it connects.
- **WebRTC Camera** (AlexxIT) — install from **HACS**. It provides the `custom:webrtc-camera` element
  the door card uses, the WebRTC transport for low‑latency video + microphone, and it runs **go2rtc**,
  the video relay, inside Home Assistant.
- **Generic Camera** — built in; used for the snapshot in the notification.

## 4.2 Get the stream key (one time)

The outdoor video is AES‑encrypted with a per‑device **stream key**. The monitor does not hand this
key out locally; it has to be fetched **once** from the vendor's cloud, with the account of the app
you used so far (vEye Pro or View Door). After that the video is fully local.

Do this **after step 3** (the key lock keeps the key from changing afterwards) and **before** you
block the monitor's internet access.

**Because the monitor is rooted, read the key straight off it** — no vendor account, no app
constants. In the kit folder, with the monitor reachable over SSH:

```
python3 tools/vimar.py getkey <MONITOR_IP>
```

(Windows: `python`.) This writes `stream_credentials.json` in the current folder. Copy it to
`/config/vimar/` in Home Assistant. Full details, the by‑hand version and a `--verify` check are in
[get-stream-key.md](get-stream-key.md).

<details>
<summary>Without root: quii‑helper (the cloud method)</summary>

If you did not root the monitor, use **[quii‑helper](https://github.com/xaer981/quii-helper)**
(Python 3.10 or newer):

1. Install it: `python -m pip install quii-helper` (Linux: `python3 -m pip install …`).
2. Follow *"Stream‑Key Bootstrap And Local Reuse"* in quii‑helper's `docs/setup.md`: create a small
   `.env` with your app account, the monitor's device ID and a handful of app constants, then run
   its bootstrap. The app constants have to be looked up as quii‑helper's guide describes.
3. It writes `stream_credentials.json` (`stream_key` + `auth_code`). Copy it to `/config/vimar/`.
</details>

> Keep `stream_credentials.json` out of any backup you share — it is your device key.

With the key lock from [step 3](03-on-device.md) the key no longer changes, so this is a one‑time
step. If the video ever stops with a *wrong key* error, read the key again the same way and replace
the file.

## 4.3 Video relay (go2rtc)

Copy `quii_lan.py` to `/config/vimar/` (next to `stream_credentials.json`).

Merge [`go2rtc.example.yaml`](../home-assistant/go2rtc.example.yaml) into `/config/go2rtc.yaml` (create
the file if it does not exist) and fill in the two addresses, then restart Home Assistant. The
`--notify` webhook is what lets the **indoor monitor take the call back** when you swipe it.

**Security: do this part (about two minutes).** The example starts with `api: listen: "127.0.0.1:1984"` and
`rtsp: listen: "127.0.0.1:8554"`. Without them go2rtc answers every device on your network without a password,
and its API can add `exec:` streams, which run commands on the Home Assistant machine. Keep those two lines (merge
them into any `api:` / `rtsp:` block you already have), use go2rtc 1.9.14 or newer, and read
[06 — Security](06-security.md). Then give the two webhooks a secret name:

```sh
python3 tools/vimar.py webhook-ids /config/packages/vimar_doorbell.yaml /config/go2rtc.yaml
```

Restart Home Assistant afterwards. The `--notify` and `--log-webhook` addresses in the exec line and the
`webhook_id:` lines in the package must carry the same names; the command keeps them in step.

The exec line ends with `#killsignal=15#killtimeout=2`. Without it go2rtc stops the relay with SIGKILL when
the last viewer leaves, so the relay cannot log why it ended and closes its socket to the monitor only
because the kernel does it. With it go2rtc sends SIGTERM and `quii_lan.py` logs `session end: go2rtc stopped
the producer (SIGTERM): the last viewer left`, flushes its pending log messages (at most 1 s) and closes the
connection itself; SIGKILL follows after 2 s if it hangs. This changes what is logged, not how the monitor sees
the end of the session (a normal TCP close either way). To see go2rtc's own side add `log: exec: debug`
(`[exec] kill with signal=15`).

## 4.4 Snapshot camera

Settings → Devices & services → **Add integration → Generic Camera**:

- **Still image URL:** `http://127.0.0.1:1984/api/frame.jpeg?src=vimar_k40955` (go2rtc listens only on the Home
  Assistant machine, see 4.3; if go2rtc is an add-on or runs elsewhere, use its address and the user name and password
  you set there: `http://user:password@<GO2RTC_IP>:1984/...`)
- **Stream source:** leave empty
- **Verify SSL:** off

Then open the new entity's settings and set its **Entity ID to `camera.vimar_door`** (the integration
first names it after the URL). This is the picture that appears in the ring notification.

**For the saved picture** (the ring notification and the later *"not answered"* both show the
caller's frame, saved at ring time as `DDMMYY_hhmm.jpg` and kept for the number of weeks you set), create a folder and
allow Home Assistant to write into it. In the **Terminal & SSH** add-on:

```sh
mkdir -p /media/vimar
```

and add to `/config/configuration.yaml` (merge into an existing `homeassistant:` block if you have one):

```yaml
homeassistant:
  allowlist_external_dirs:
    - /media
```

Restart Home Assistant after this. Without it the notifications still work, but with no picture.

> The pictures are in Home Assistant's **media** folder, so they can only be opened by a logged-in
> user (the companion app logs in by itself to show them in the notification). They are also visible
> in **Media → Local media → vimar**. If `/media` does not exist on your install (Home Assistant
> Container/Core), use the folder set as `media_dirs: local:` instead.

## 4.5 The package

Copy [`vimar_doorbell.yaml`](../home-assistant/vimar_doorbell.yaml) to
`/config/packages/vimar_doorbell.yaml`. If you have not used packages before, add this to
`/config/configuration.yaml`:

```yaml
homeassistant:
  packages: !include_dir_named packages
```

Edit the **PHONES table** near the top of the file — one line per phone/user:

```yaml
USER_ID_1: {notify: mobile_app_YOUR_PHONE, interactive: binary_sensor.YOUR_PHONE_interactive}
```

- `USER_ID_1` — Settings → People → Users (Advanced mode) → open the user → **ID**
- `mobile_app_YOUR_PHONE` — Developer tools → Actions → search `mobile_app`
- `binary_sensor.YOUR_PHONE_interactive` — enable **Interactive** in the companion app's sensors

Put the same Interactive sensors into the *"hang up when the phone screen goes off"* automation's
trigger list. Check the configuration (Developer tools → YAML) and restart Home Assistant.

### Central Vimar logs

The package adds the **Vimar - log verbosity** selector. INFO is the default; WARNING and ERROR reduce noise, while DEBUG adds protocol, connection and camera-frame diagnostics. The monitor receives the setting over its existing MQTT connection. Camera-relay logs are sent by `quii_lan.py` to a local-only webhook.

Enable Home Assistant's logger integration in `/config/configuration.yaml` so INFO and DEBUG messages from the custom `vimar.*` loggers are not filtered out. Merge this into an existing `logger:` section rather than adding a second one:

```yaml
logger:
  logs:
    custom_components.vimar_k40955: debug
```

All Vimar logs (monitor, camera relay, card and the `say` action) are written under the integration's logger
`custom_components.vimar_k40955.*`, so with the integration installed you can open **Settings → System → Logs →
Filters** and choose *Vimar K40955 door card*, or search for `vimar_k40955`. (Before card 1.0.4 they were called
`vimar.*`; change an old `vimar: debug` line to the one above.) The integration's own *Enable debug logging* button
switches the same loggers.

The messages appear under **Settings → System → Logs → Home Assistant → Show raw logs**. The condensed view stores warnings and errors only; use **Show raw logs** for INFO and DEBUG. The selector's state is restored by Home Assistant and republished when Home Assistant starts. Keep DEBUG on only while diagnosing a problem.

**What each source logs** (all appear under the logger names below):

| Logger | Source | Lines worth knowing |
|---|---|---|
| `custom_components.vimar_k40955.camera` | `quii_lan.py` (webhook) | `start …` (pid, parent pid, notify/log-webhook), `play accepted after X s`, `session end: <reason>; ran X s, N frames`, camera-off restart and its 60 s suppression, hang-up notice from the monitor, `waited X s for the previous session` |
| `custom_components.vimar_k40955.card` | `vimar-door-card.js` (`system_log.write`) | `[user/app\|browser HH:MM:SS.mmm visible\|hidden] video opened: <why>`, `video closed: <why>`, `page hidden …`, `Hang up …`, call-state transitions (DEBUG) |
| `custom_components.vimar_k40955.bridge` | `vimarbridge.c` (MQTT) | state changes, `mainapp: live session opened (40)` / `closed (41) after N s[, held back …]` |

`quii_lan.py` also writes the same lines, with millisecond time stamps and its pid, to its `--log` file, which is
the only copy when Home Assistant is down or slow (the first failed webhook post is noted there once; the
`session end` line carries the count of lost messages). Messages of one relay run share the `[pid]` prefix, so
a restart loop is easy to see.

`custom_components.vimar_k40955.card` lines are sent only while the log selector allows their level (the same selector as above; a missing
selector means INFO). Set `log: false` in the card configuration to stop them.

The camera webhook is `vimar_k40955_log` and is restricted to local requests (and, once you have run `vimar.py webhook-ids`, carries a secret suffix, see [06](06-security.md)). Keep the go2rtc exec source on the same trusted LAN as Home Assistant; do not expose this webhook externally.

## 4.6 The door card and view

*With HACS you can skip the next two paragraphs: see [Install the door card with HACS](../README.md#install-the-door-card-with-hacs-optional).*

Copy `vimar-door-card.js` to `/config/www/` (create the folder `www` if it does not exist; a new
`www` folder needs one restart of Home Assistant).

Settings → Dashboards → ⋮ → **Resources → Add** → URL `/local/vimar-door-card.js`, type **JavaScript
module**. Then add a new dashboard view from [`door_view.yaml`](../home-assistant/door_view.yaml)
(⋮ → Edit in YAML, paste). It is laid out like the stock call screen: video, slide‑to‑open‑gate, round
Answer / Hang up.

> Keep this out of your dashboard's **first** view: opening it starts the video, which occupies the
> indoor monitor while it streams.

**Background and screen off.** When the page becomes hidden (app in the background, screen off, browser tab
hidden) the card closes the video and releases the microphone at once, and logs `video closed: page hidden`.
It does not use the stock card's 5 s timer: the Android app freezes page timers in the background
(`WebView.pauseTimers`), so a timer never fires there, while the `visibilitychange` event is still delivered.
The same is done when the video **ends while the page is already hidden** (the call ended by the screen-off
hang-up, the ring ended, the call was taken over; log, at DEBUG: `video closed while the page is hidden: stream
released now …`) and when the page is hidden within 5 s **after** the video was closed (Hang up, screen switched
off right away; log: `page hidden, no video open: stream released now …`): the stream is released at once
instead of waiting for the frozen timer. Without this the phone stayed a go2rtc consumer, and the
indoor monitor stayed occupied, until the app was force-stopped: [update-card-background-fix.md](updates/update-card-background-fix.md).
go2rtc notices the closed WebRTC connection after about 5–6 s and then stops the relay (see 4.3). When the
page is visible again the card shows **Start video**; it does not reconnect by itself, because that would
open a new session on the indoor monitor each time you unlock the phone.

If **you** own an HA call (you answered from HA) the video is kept in the background by default, as before: the
screen-off automation (4.7, *Interactive* sensor) and the 120 s limit end the call. To close the video and end
the call as soon as the page is hidden, set `hidden_ends_call: true` in the card configuration.

**Video transport (WebRTC / MSE).** Chosen in the integration's options: *Settings > Devices & services > Vimar K40955 >
cogwheel (Configure) > Video transport in the door card* (card 1.0.6):

| Option | What you get |
|---|---|
| **WebRTC** (default) | video, door audio and your phone's microphone: you can talk to the door |
| **MSE** | video and door audio only, **no microphone: you cannot talk to the door**. It goes through the normal Home Assistant address, so it also works on a mobile network where WebRTC cannot connect (see [4.9](#49-away-from-home-remote-access)) |

The option is **for all phones** (it is not per device). The integration publishes it as the state of
`sensor.vimar_k40955_video_mode`, which the card reads; nothing is sent to the monitor or the bridge. `mode: mse` in
one card's configuration overrides the option for that card. A change applies the next time the video is started: a
running video keeps its transport (an immediate restart would restart the camera relay and the indoor monitor's
session within seconds, T35), and the card says so under the video. While MSE is in use the card shows the note
"no microphone". The change is logged by the card (`video transport option: webrtc -> mse`) and by the integration.
(Card 1.0.5 had a switch under the video instead; it was removed in 1.0.6.)

## 4.7 Companion app settings (Android)

On each phone, in the Home Assistant companion app:

| Setting | Why |
|---|---|
| **Autoplay videos** (Settings → Companion app) | door audio plays on answer without tapping the speaker |
| **Internal URL = your HTTPS URL** | the phone only grants the microphone (talk‑back) to a secure page |
| **Interactive** sensor enabled | screen‑off = hang up for the owner of the call |
| Notification channel **"doorbell"** importance/sound | set the ring sound once, on the first notification |

## 4.8 Try it

Block the monitor's internet at the router, then press the doorbell:

- a notification arrives at once, and a snapshot of the caller appears in it a few seconds later;
- tapping it opens the door view with live video (the monitor keeps ringing too);
- **Answer** gives you two‑way audio; **the slide** opens the gate; **Hang up** ends your side;
- answering or swiping on the indoor monitor takes the call back;
- if **nobody answers** (not on a phone, in HA or on the monitor), the notification stays, with the
  caller's picture and the text **“hh:mm : not answered”** (the time of the ring), until you dismiss
  it or the next ring. To make it un‑swipeable, set `persistent: true` in the *"not answered"*
  automation. The pictures are in `/media/vimar/` (Media → Local media → vimar), named `DDMMYY_hhmm.jpg`; a nightly automation
  deletes those older than the number of weeks you set.

**Save button.** The floppy-disk button on the video saves the current frame in the same folder
(`/media/vimar/`, named `DDMMYY_hhmmss.jpg`) instead of downloading it to the phone.

**Settings pop-up (optional).** The cog under the video in [`door_view.yaml`](../home-assistant/door_view.yaml) opens a pop-up (needs the *browser_mod* integration from HACS) with: save a picture
at every ring (on/off), weeks to keep the pictures, a button to the saved pictures, minutes the ring
notification stays, and **High quality video**: 896×576 instead of 352×288 for the video and the
saved pictures. Switching takes about 15 s: the monitor's own program restarts (its screen too), an
open video reconnects by itself, and it never happens during a ring or a call (it waits until the
monitor is free). Keep the monitor's REC button on *off* or *picture* while HQ is on: video recording
uses the same picture stream.
Set the values once after the first restart: new numbers start at 1 and new switches start off.
With *save a picture* off nothing is stored; the ring notification shows a live frame and
*"not answered"* has no picture.

The same pop-up shows the monitor's **CPU usage, CPU load, memory used and memory available**
and has a **Reboot** button (asks for confirmation first). They are ordinary entities of the *Vimar
K40955* device (`sensor.vimar_k40955_cpu_usage`, `…_cpu_load_1_min`, `…_memory_used`,
`…_memory_available`, `button.vimar_k40955_reboot_monitor`), so you can also put them on any other
dashboard, graph them, or use them in automations (for example, press the reboot button when
*Memory available* stays very low). If your entity ids differ, check *Settings → Devices → Vimar
K40955* and adjust the ids at the end of the pop-up in `door_view.yaml`.

## 4.9 Away from home (remote access)

**Symptom.** The video works on your home Wi-Fi and on some other Wi-Fi networks, but on a mobile network
(SIM) the card shows the loading spinner forever. The logs look normal: the relay starts, `play accepted` is
logged, go2rtc connects the audio source. Only the delivery to the phone fails.

**Why.** Starting the video has two parts:

1. *Signalling*: the phone asks Home Assistant for the stream. This goes through your normal Home Assistant
   address, so it works from anywhere.
2. *The media*: go2rtc sends the video straight to the phone over WebRTC (go2rtc listens on port 8555, TCP and UDP).
   Without any open port, go2rtc and the phone find each other with a public STUN server and *UDP hole
   punching* (both send packets at each other at the same moment). This is go2rtc's default and it works
   when both routers keep one outside port per phone/go2rtc socket.

Some mobile networks do not: their carrier NAT gives a different outside port for every destination
("symmetric NAT"). The outside address that the phone learned from the STUN server is then useless for
reaching your home, the packets are dropped, and the connection never forms. go2rtc's own documentation says
that this affects about 20 % of users.

**How to check whether your mobile network is symmetric.** On the phone, on mobile data, open
`https://webrtc.github.io/samples/src/content/peerconnection/trickle-ice/`, add a second STUN server
(`stun:stun.cloudflare.com:3478`) next to the preselected Google one, and press *Gather candidates*. Compare the
port of the two `srflx` lines (IPv4):

| Result | Meaning |
|---|---|
| same outside port for both servers | not symmetric; hole punching should work, look for another cause |
| different outside ports | symmetric NAT: the phone cannot be reached by hole punching |
| no `srflx` line | UDP to the STUN servers is blocked on that network |

Observed once (2026-12-02): the same phone, same socket, got different outside ports from two STUN servers on
mobile data (symmetric), and one port kept as it was on a Wi-Fi network (works). The test shows what the phone's
network does; it does not by itself prove that this is why a given video fails. The go2rtc log with
`log: webrtc: debug` shows what the phone and go2rtc actually exchange.

**What fixes it.** The home side must accept a connection that the phone starts. A symmetric NAT on the phone's
side is then harmless.

| Option | Notes |
|---|---|
| VPN into the home network (WireGuard, Tailscale) | no port opened to the internet; talk-back keeps working; the phone behaves as if it were at home. Recommended |
| Forward 8555 (TCP and UDP) | see below |
| TURN relay on a server of your own | works everywhere; needs a server and credentials in go2rtc's `ice_servers` |
| the **MSE** video transport (4.6; integration options, cogwheel) | video and door audio through the normal Home Assistant address; no microphone, so no talk-back. Applies to all phones |

**Forwarding 8555.** On the router forward port 8555, **TCP and UDP**, to the machine that runs go2rtc (not a DMZ,
UPnP off), make sure the add-on or container publishes that port, and tell go2rtc its outside address in
`go2rtc.yaml`:

```yaml
webrtc:
  candidates:
    - stun:8555        # dynamic home IP: go2rtc finds the outside address itself (go2rtc docs)
    # - 203.0.113.10:8555   # or a fixed public address
```

Security notes (not an audit; 8555 itself has no known advisory that was found, which does not prove it is safe):

- Forward **only 8555**. Never forward go2rtc's web port **1984** (or 8554): the go2rtc API can add `exec:` streams,
  so reaching it means running commands on the machine. Published go2rtc advisories concern that API and web UI
  (GHSL-2023-205 to -207; ZDI-26-560, command injection fixed in go2rtc 1.9.14).
- Keep go2rtc current (at least 1.9.14); for the built-in or add-on version, update Home Assistant or the add-on.
- The port carries only WebRTC sessions that were set up through your logged-in Home Assistant, and the media is
  encrypted. It still is a new internet-facing service (a WebRTC stack) that port scanners will find.
- Check from a mobile network, with Wi-Fi off, that `http://<your public address>:1984` and `:8554` do **not** answer.

## Notes & limits

- Video is **H.264 Main, 352×288**. Chrome and the Android app play it over WebRTC (with microphone).
  Firefox's WebRTC is Baseline‑only, so for Firefox use a card in `mode: mse` (video + door audio, no
  microphone) and answer from Chrome or the app.
- Talk‑back needs the HTTPS internal URL (4.7). Without it you still get video and door audio.
- If the Lua patch was skipped in step 3 (other firmware), set `autostart_ringing: false` in the
  door view: starting the video during a ring would then answer the call.

## Open points

### Audio from the phone to the door does not always work

**Status:** fix in (T58), tested on the monitor in two calls on 2026-12-18: talk-back worked both times. Listening at the
door is not affected. Still open: a short gap of dropped talk-back chunks at the start of speech seen once (below).

**Symptom.** After answering from Home Assistant the door audio plays, but what you say on the phone is not
heard at the door. The camera and ring are fine. Seen once so far (2026-11-25); whether it happens on every
answer or only some is not yet known.

**What the logs show** (`custom_components.vimar_k40955.audio`, with the log selector on DEBUG), right after `relay: mainapp stood down, audio on`:

```
AI active: 8000 Hz, 16-bit, 320 samples/frame, 30 frames; AO available (not enabled until backchannel SETUP)
AO attr read: rate=16000 bits=16 mode=3 samples=640 frames=30; provisional slot=1280 bytes
WARNING AO slot header unexpected: seq=0 bits=16 mode=3 (attr bits=16 mode=3); disabling talkback
WARNING AO talkback disabled: cannot prime first AO slot
stats 2s: door_frames=50 ... ao_slots=0 bc_bytes=0 ... rx_pkts ch2=16 (talk-back expected on ch2)
```

- The microphone packets from the phone arrive at the helper (`ch2=16` per 2 s) but nothing is played
  (`ao_slots=0`, `bc_bytes=0`): the helper switched talk-back off for the rest of the call.
- The check that fails is the slot's sequence number (`seq == 0` in `ao_write_slot`, `on-device/vimaraudio/vimaraudio.c`).
  Bits and mode of the slot match the attributes, so the slot format is right.
- The slot was requested about 14 ms after `AO_ENABLE` (`AI active` line to the warning).

**Cause (confirmed 2026-12-18).** Right after `AO_ENABLE` the first output slot sometimes keeps `seq == 0`, and the
helper did not retry. In a logged call it stayed at 0 for 550 ms (15 polls); after a disable and a new `AO_ENABLE` the
first poll had a valid slot. In another call the first `AO_ENABLE` worked at the first poll. So waiting longer does
not help, a new `AO_ENABLE` does. Why the first one fails is not known.

**Not caused by** the background-video change (the audio helper was not modified by it); the new logging only
makes the failure visible.

**What T58 changes in `vimaraudio.c`** (written against a simulated AO driver, `on-device/vimaraudio/test_talkback.c`):
- After `AO_ENABLE` the first slot is polled on the normal loop passes for up to 200 ms (nothing blocks); if `seq` stays 0
  the engine is disabled and enabled again after 300 ms, at most 10 tries per call (about 5 s). Wrong bits/mode still
  stops at once. (First version: 500 ms / 1 s / 5 tries; in the logged call that made talk-back usable 1.6 s after the
  audio opened.)
- A talk-back chunk that finds no slot is dropped (counter `ao_err` in the stats line), not queued. 25 failures in a
  row (about 0.5 s) count as a lost engine and take the retry path instead of switching talk-back off for the call.
- The talk-back source lock moves to a speaking source when the locked one has not *spoken* for 2 s (before: had not
  *sent* for 2 s, which a silent WebRTC card never satisfies).
- The INFO line `AO talkback active N ms after AO_ENABLE (try K)` says how long the start took; every not-ready poll logs
  `seq` and `kva` at DEBUG. A run of dropped chunks logs `AO no slot for talk-back audio` at its start and
  `AO slots back after N dropped chunks` at its end (N x 20 ms of speech lost).

**Seen once, not explained.** In the call whose first `AO_ENABLE` failed, the first speech came about 1 s after talk-back
became active and the first 2 s stats window showed `ao_err=17` (about 0.34 s of speech dropped, then none). In the call
whose first try worked and where speech started 50 ms later, the first window was clean (96 of 96 chunks written).
It is not known whether the failed first try or the 1 s without any write caused it. The two new log lines show it.

**Test of the T58 fix** (on the monitor, log selector on DEBUG, `custom_components.vimar_k40955.audio` logger)
1. Rebuild `dist/vimaraudio`, run `vimar.py install <MONITOR_IP>` and reboot the monitor ([3.3](03-on-device.md)).
2. Answer 10 calls from the phone, each time speaking for a few seconds. For each call note the `AO talkback active`
   line (ms and try) and whether the door heard you.
3. A good call shows `AO talkback active … (try N)` and `ao_slots` > 0 with `ao_err=0` in the stats lines. `(try 2)` or
   higher, or `first slot not ready` lines, are the start-up failure being recovered. `ao_err` > 0 in the first stats
   window after the `first speaker` line means the start of the sentence was cut; the two `AO no slot` / `AO slots back`
   lines give the length. Speak after 1 to 2 s, as in a normal call, not at the very moment of pressing Answer.
4. Still no talk-back: look for `stays at seq 0` / `no AO slots` / `AO slot header unexpected` (what failed), `ch2=0`
   (the phone's microphone never reached the helper: HTTPS or microphone permission) and `other_talkers_dropped` > 0.
5. Repeat with a second dashboard open (a silent card must not take the talk-back).
6. Not fixed or worse: put the previous helper back with `ssh root@<MONITOR_IP> "cd /mntfs/vimarbridge && cp -p vimaraudio.prev vimaraudio"`, then reboot.

## If something does not work

| Problem | Look at |
|---|---|
| No ring event, gate button does nothing | `vimar.py status` ([3.4](03-on-device.md#34-check)); MQTT user/password in `bridge.conf`; the broker's certificate changed → [Changing something later](03-on-device.md#changing-something-later) |
| No video, log says *wrong key* | fetch the stream key again (4.2); is the key lock active (3.4)? |
| No video, relay log `NO REPLY to the live open` / `never reached play` | the monitor changed its stream key (SyncTime): [key-rotation.md](key-rotation.md); test with `quii_lan.py … --probe 5` |
| Video works, no door audio / no talk‑back | `vimaraudio started` in the status (3.4); HTTPS internal URL and Autoplay (4.7) |
| The indoor monitor says *device occupied* | a phone or dashboard is showing the video; close it (see the note in 4.6) |
| With *save a picture at every ring* on: the chime stops after 3-4 s, the monitor's screen goes black, the Hi-Fi chime automation does not run | the bridge cut the ring's camera when the snapshot's viewer left: update `vimarbridge`, [update-ring-fix.md](updates/update-ring-fix.md) |
| The video spins forever on mobile data, works on Wi-Fi | the phone's mobile network cannot be reached for the media (symmetric NAT): see [4.9](#49-away-from-home-remote-access) |
| The video keeps running with the phone locked | look for `custom_components.vimar_k40955.card … page hidden` in the logs; none means the app did not deliver `visibilitychange` (note the app version); `hidden_ends_call` (4.6); the go2rtc line in 4.3 |
| The phone is still a go2rtc consumer (WebRTC, Android user agent) minutes after Hang up or after a call ended with the screen off, the monitor stays occupied | the video ended while the screen was off (or within 5 s of Hang up) and the frozen timer never closed the stream: update the card to **1.0.3** (the log must show `card 1.0.3 loaded`; if not, an older copy is loaded first), [update-card-background-fix.md](updates/update-card-background-fix.md) (until then: force-stop the app) |
| The indoor monitor's screen is interrupted every few minutes | a stale viewer keeps the relay alive: every relay restart opens a new session on the monitor. Look at `session end:` lines and their `ran … s` |
