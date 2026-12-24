# 6 — Security

This kit puts a rooted door intercom, a video relay and a "open the gate" button on your home network.
This page lists what is exposed, what to do about it, and how to check from another computer that it worked.
It is a checklist for a normal home network, not an audit. Do the **Must** items; the rest depends on how much you
trust the devices on your network.

> **Who can reach what.** "Your network" means every device that can send packets to your Home Assistant machine
> and to the monitor: phones, TVs, cameras, guests, a hacked smart plug. Several defaults below are safe only if
> you trust all of them. The steps here make them safe even if you do not.

| What | Risk if left as it was | What to do | |
|---|---|---|---|
| go2rtc web API (1984) and RTSP (8554) | any device on the network sees the video without a password, and can **run commands** on the Home Assistant machine (the API can add `exec:` streams) | [go2rtc](#go2rtc) | **Must** |
| The monitor's MQTT login | it can by default read and write **every** topic, including the ones that open the gate | [Broker login](#broker-login) | Optional, check that it works |
| Webhook names | a LAN device can post fake "swipe" and log events | [Webhooks](#webhooks) | Should |
| `vimar_k40955.say` | a Home Assistant user can make `ffmpeg` read any file or URL | updated: [say action](#the-say-action) | done by updating |
| Commands replayed by the broker | a stored (retained) "open gate" is executed again after every reconnect | updated: [Retained commands](#retained-commands) | done by updating (needs the new `vimarbridge`) |
| The kit you download | a changed zip or HACS package runs as root on the monitor / on every dashboard | [Check what you install](#check-what-you-install) | Should |
| Network layout | the monitor can talk to everything, and everything to it | [Network](#network) | Should |

## go2rtc

go2rtc listens, by default, on **1984** (web page and API), **8554** (RTSP) and **8555** (WebRTC media). The first two
need no password, and the API can create a stream that runs a command. The vendor of go2rtc says so in its own
README ("If an attacker gains access to the API, you are in danger"), and a command-injection flaw in it was fixed in
**1.9.14** (ZDI-26-560).

1. Use go2rtc **1.9.14 or newer**. With the *WebRTC Camera* integration that manages it, update the integration;
   with the add-on, update the add-on.
2. Keep the two ports on the Home Assistant machine. [`go2rtc.example.yaml`](../home-assistant/go2rtc.example.yaml)
   now starts with

   ```yaml
   api:
     listen: "127.0.0.1:1984"
   rtsp:
     listen: "127.0.0.1:8554"
   ```

   Merge these lines into your `go2rtc.yaml` (if you already have an `api:` or `rtsp:` block, add the `listen:` line
   to it) and restart Home Assistant. Leave `webrtc:` alone: port **8555** carries only encrypted media for sessions
   that your logged-in Home Assistant started, and the card needs it.
3. The *WebRTC Camera* integration, the card and the Generic Camera snapshot all reach go2rtc through
   `localhost`, so nothing else changes. The Generic Camera URL is now `http://127.0.0.1:1984/api/frame.jpeg?...`
   ([4.4](04-home-assistant.md#44-snapshot-camera)). go2rtc's own page is then only reachable on that machine; from
   your PC use `ssh -L 1984:127.0.0.1:1984 <user>@<HA_IP>` and open `http://127.0.0.1:1984`.
4. **Add-on, Docker with its own network, or another machine?** Then `127.0.0.1` would also lock Home Assistant out.
   Instead set a user name and password in go2rtc (`api: username / password`, and for the add-on its own options),
   and let only Home Assistant's address reach 1984 and 8554 (firewall rule, or publish the ports as
   `127.0.0.1:1984:1984` in Docker).
5. *Stricter (optional):* go2rtc can refuse every `exec:` program that is not on a list (`exec: allow_paths:`). The
   list holds the first word of the command, so listing `python3` still allows any `python3` command. For a real
   limit make the relay executable (`chmod +x /config/vimar/quii_lan.py`), start it by its full path in the
   `exec:` line, and list exactly that path (plus `ffmpeg` if you use go2rtc's ffmpeg sources):

   ```yaml
   exec:
     allow_paths: [/config/vimar/quii_lan.py, ffmpeg]
   ```

   This was written from go2rtc's documentation and source, not tried on a running installation. Try it, look at
   the go2rtc log, and take it out again if the stream does not start.

**Check (from another computer on the network, with nmap):**

```sh
nmap -Pn -p 1984,8554,8555 <HA_IP>
```

1984 and 8554 must show `closed` or `filtered`. 8555 may be `open`. Also try `http://<HA_IP>:1984` in a browser: it
must not load.

## Broker login

The monitor logs in to the Home Assistant MQTT broker with a Home Assistant user, over TLS, and checks the broker's
certificate (it is pinned). That protects the link. It does not limit what the login may do, and the password is
stored on the monitor. Treat the monitor like any small device that could be taken apart or hacked: give its login
only the rights the bridge needs.

> **Does it work on your broker? Test it before you rely on it.** The rules below are tested against a stock
> Mosquitto (`tests/test_broker_acl.sh`). On the Home Assistant Mosquitto add-on (2.1.2) they were **not enforced for a
> login that is a Home Assistant user**: the add-on's own login plugin approved the publish, and the login could read
> every topic. A *local* login (add-on option `logins:`) has not been tried. Use the check at the end of this
> section; if it does not print `Not authorized`, the list does nothing on your broker, so take it out again and rely
> on the other measures on this page.

With the Mosquitto add-on this is an access list. [`mosquitto-accesscontrollist.example`](../home-assistant/mosquitto-accesscontrollist.example)
contains the exact rules (the file explains each step). They give the monitor's user:

- read: `vimar/k40955/cmd/+` (the buttons) and `homeassistant/status`;
- write: its own state, event, stats, log and status topics and its own discovery messages;
- nothing else, and in particular **no** write access to `vimar/k40955/cmd/…`, so a login taken from the monitor
  cannot press "open gate" by itself.

**Before you switch it on:** once an access list is active, every login is checked against it. A user with no block
can neither publish nor subscribe. Write a block for each MQTT user you have (Zigbee2MQTT, ESPHome devices, other
tools), the add-on's documentation requires blocks for `homeassistant` and `addons` as in the example, and restart
the add-on. Keep a note of the old settings so that you can go back.

**Check (needs `mosquitto-clients`):** with the monitor's login, the broker must take its own messages and refuse
the command topics:

```sh
mosquitto_pub -h <HA_IP> -p 8883 --cafile broker.pem --insecure -u vimar -P '<password>' -V mqttv5 -q 1 \
  -t vimar/k40955/cmd/open_gate -m PRESS
# must print: Warning: Publish 1 failed: Not authorized.
```

(`--insecure` only skips the host name check of the self-made certificate; `broker.pem` is the one the installer
saved.) The same rules are tested automatically against a Mosquitto in `tests/test_broker_acl.sh`.

**What the access list does not stop:**

- **Home Assistant itself.** Any Home Assistant user or integration that can call `mqtt.publish` can press the
  buttons, and anything that can call the **Open gate** button entity can open the gate. Do not expose that button to
  voice assistants or to guests' accounts, and keep "administrator" for people you trust.
- **A stolen Home Assistant password or token** works exactly like its owner.
- **Someone who can fool the network** (ARP spoofing on the same Wi-Fi/VLAN) can pretend to be Home Assistant to the
  monitor's audio helper, see [Network](#network).

### Retained commands

A command is an action, not a state. If a "PRESS" is ever published **retained**, the broker stores it and hands it
to the bridge again on every reconnect, which would repeat it over and over. The new `vimarbridge` ignores any
command that arrives with the retain flag (and logs `ignored retained command …`); the log-level setting, which is a
state, still works retained. This needs the updated program on the monitor:
[update guide](updates/update-security-hardening.md). Until then, never publish the buttons with `retain: true`
(the package does not).

## Webhooks

`vimar_k40955_swipe` and `vimar_k40955_log` accept POSTs from the local network only (`local_only: true`). Their
names are public, because they are in this repository, so any local device can use them. Give them secret names:

```sh
python3 tools/vimar.py webhook-ids /config/packages/vimar_doorbell.yaml /config/go2rtc.yaml
```

(use the paths of your copies). It appends a random 32-character suffix to both names in both files, keeps them in
step if you run it again, and `--rotate` replaces the suffix. Restart Home Assistant afterwards. Do not post the names
in issues or forums. If you put Home Assistant behind a reverse proxy, set `use_x_forwarded_for` and
`trusted_proxies` correctly: otherwise requests from the internet can look "local".

## The `say` action

`vimar_k40955.say` plays text or a file at the door. After the update:

- `media:` must be an absolute path inside `allowlist_external_dirs`, **or** an `http(s)` URL that starts with an
  entry of `allowlist_external_urls` (add it under `homeassistant:` in `configuration.yaml`). Anything else
  (`concat:`, `pipe:`, `tcp://`, `file://`, relative paths, other hosts) is refused before ffmpeg sees it. A URL that
  worked before now needs that entry.
- ffmpeg is started with a protocol list that matches the source (a local file cannot open URLs, a URL cannot read
  local files).
- A call cannot send the audio client to another machine: if the monitor IP is set in the integration options, a
  different `host:` in the call is refused; without it the call must name a private LAN IP address.

Who may call the action is Home Assistant's decision: it is a service, so any user that can run services can use it.

## Network

- Put the monitor on its own network (IoT VLAN or guest Wi-Fi) with **no internet**, as the guide already assumes.
  It needs to reach Home Assistant on **8883** (MQTT over TLS) and that is all. Home Assistant needs to reach the
  monitor on **8554** (door audio and talk-back) and **34567** (video); your PC needs **22** (SSH, your key only,
  password login is off) when you install or update.
- The monitor's audio helper (`8554`) answers only the address in `media.conf` (`ha_ip=`). That is an address check,
  not a password: a device on the **same** network segment as Home Assistant and the monitor can still claim the
  address (ARP spoofing). A separate segment for the monitor, with Home Assistant reaching it through the router,
  closes that.
- The monitor's firmware has its own network services (the video service on 34567, and possibly more: the vendor's boot
  script also starts a debug program whose ports were not examined). This kit does not change them. Block everything
  to the monitor except the ports above, and keep it away from the internet.
- Do not forward 1984, 8554 or the monitor's ports on your router. For remote video use a VPN, or forward **only**
  8555 as in [4.9](04-home-assistant.md#49-away-from-home-remote-access).

**Check (from a computer that is not Home Assistant):**

```sh
nmap -Pn -p 22,8554,34567 <MONITOR_IP>
ssh -o PubkeyAuthentication=no -o PreferredAuthentications=password root@<MONITOR_IP>   # must say: Permission denied
```

`8554` may show `open`: the helper accepts the connection and drops it if the address is wrong. To see that, run
`ffplay rtsp://<MONITOR_IP>:8554/k40955` from that computer: it must not play.

## Check what you install

Everything in this kit runs with power: the programs run as root on the monitor, the HACS package puts a script on
**every** dashboard of your Home Assistant (so it can see what you see there), and the helper tool sends a password to
the monitor. So check where it came from.

- **The kit zip.** Download `vimar-k40955-kit.zip` and `vimar-k40955-kit.zip.sha256` from the
  [Releases page](https://github.com/luigi-pi/vimar-doorbell-k40955-ha/releases) and run
  `sha256sum -c vimar-k40955-kit.zip.sha256` (Windows: `certutil -hashfile vimar-k40955-kit.zip SHA256` and compare).
  Both files come from the same place, so this shows a damaged download, not a replaced release.
- **Build provenance.** Releases built from the version of the workflow in this branch also carry a signed GitHub
  attestation, which says which commit and workflow built the zip:
  `gh attestation verify vimar-k40955-kit.zip --repo luigi-pi/vimar-doorbell-k40955-ha`. This is new; it
  appears from the next release on, and has not been run on a release yet.
- **`dist/SHA256SUMS`.** The tools check the programs in `dist` against it before sending them to the monitor. It
  finds a damaged copy or a single swapped program; it cannot find a whole replaced kit.
- **Build it yourself** ([building.md](building.md)) if you want to run only code you compiled. The two source
  downloads are pinned by checksum.
- **HACS.** Install a **release version** (in HACS, *Redownload → pick the version tag*), not the `main` branch, and
  read what changed before you update.
- **Recovery step.** `vimar.py serve` now offers its files only to the monitor's address, prints a hash to check
  on the console, and the script checks every file it downloads ([step 3](02-root-and-backup.md#step-3--log-in-temporary-ssh-server-in-ram)).

## For the maintainer of a copy of this repository

Not code, so not part of any update; these are the settings that protect the code. They are in GitHub, under
*Settings*, and need your own account:

- Two-factor login (a passkey or an authenticator app) on the account. Whoever gets the account can change what
  HACS users install.
- A rule for `main` (*Settings → Rules*): no force pushes or deletion; pull request or status check
  *Build the kit* before merging. Only add "require pull request" if you accept that you cannot push straight to
  `main` any more (administrators can be allowed to bypass it).
- A tag rule for `v*`: no deletion or moving of published tags. Sign release tags (`git tag -s`).
- Turn on *Private vulnerability reporting* and *Dependabot alerts* (*Settings → Code security*).
- *Settings → Actions → General*: workflow permissions "read repository contents" by default (the workflow already
  asks for more only where it needs it).

## What is not covered

- The vendor firmware on the monitor and the vendor's own services; this kit does not patch them.
- **Dropbear.** The SSH server in the kit is built from Dropbear 2025.89, pinned by checksum. Newer versions exist;
  the fixes after 2025.89 that were looked at concern the client, scp or settings this kit does not use, and the
  kit allows key login only. To move to a newer one change `DROPBEAR` and `DROPBEAR_SHA256` in `build.sh` (take the
  checksum from the official release page), check that the two patches still apply (the build stops if not), and
  test it on a monitor you can still reach through the serial console.
- Your router, your Wi-Fi password and the devices on your network.

Reporting a problem: see [SECURITY.md](../SECURITY.md).
