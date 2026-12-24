# Update: the door card lets go of the video when the screen is off (card 1.0.3)

**Who needs this.** You, if you use the door card on an **Android phone** and the video ends while the screen is
off, or you switch the screen off within a few seconds after it ended, for example:

- you pressed **Answer**, switched the screen off during the call, and the **screen-off hang-up** ended the call,
- you pressed **Hang up** (or closed the video) and switched the screen off within a few seconds,
- the ring or the call ended by itself while the phone was locked,

and then:

- the phone stays in go2rtc's list of consumers (a WebRTC connection with the Home Assistant app's user agent)
  for minutes,
- the camera relay (`quii_lan.py`) keeps running and the **indoor monitor stays occupied**,
- only force-stopping the Home Assistant app frees it.

> **Status.** Card **1.0.3** (the fix itself is from 1.0.2; 1.0.3 adds one log line, `card 1.0.3 loaded`, so a log
> shows which copy of the card a phone really runs, see step 4). It replaces 1.0.1, which only covered the second case above (screen off within
> 5 s *after* Hang up); a test on a real phone showed that a video that ends *while the screen is already off*
> (the first case) was still left open. Both are covered now. The change is small and was checked with a script
> against the real card file (fifteen cases; the same script fails on 1.0.1 for the new case). **Tried on a real
> phone** (Android 13, Home Assistant app 2026.11.1, K40955 firmware V401R001B002): after *Answer* and a screen-off
> hang-up the log showed `stream released now` and, 30 ms later, go2rtc's `session end`, and the go2rtc page
> listed no consumer. Step 4 is the same test on your phone, and [Going back](#going-back) undoes it. **If you already installed 1.0.1, install this
> one too.**

## What was wrong, in plain words

When the video closes, the stock WebRTC card does not stop its stream at once. It waits **5 seconds** (a timer)
in case the video is started again. The Android app **freezes all timers** as soon as the screen goes off or the
app goes to the background. If that happens inside the 5 seconds, the timer never runs: the stream stays open
until the app is opened again or force-stopped. The card already closed the stream immediately when the screen
went off *during* a video, but not when the video ended while the screen was already off, nor in the 5 seconds
*after* one.

## What this update changes

Only the **card file** (`vimar-door-card.js`). It now closes the stream at once instead of waiting for the frozen
timer in two situations: (1) the video ends **while the page is hidden**, (2) the page becomes hidden while the
video is already closed and its stream element is waiting for the timer. It also names the phone `app` instead of
`browser` in the log lines (cosmetic).

Nothing else is touched, on purpose:

| | |
|---|---|
| The monitor programs (`vimarbridge`, `vimaraudio`), the ring fix | untouched |
| go2rtc, `quii_lan.py`, the MQTT package, scripts | untouched |
| Starting the video, its speed, Answer, talk-back, Hang up with the screen on | untouched: the new code runs only while the page is **hidden** and the video is closed |
| A video on screen | never touched: the element must be off screen |

## Step 1 - see how your card is installed

Home Assistant → **Settings → Dashboards → ⋮ → Resources**.

- `/local/vimar-door-card.js` is listed → you installed it **by hand**: do step 2A.
- It is not listed, and **HACS** shows *Vimar K40955 door card* → do step 2B.

## Step 2A - by hand (`/config/www`)

1. Get the new file. On the Debian PC (the folder you cloned for the ring fix):
   ```sh
   git -C ~/vimar-ringfix pull
   ```
   The file is `~/vimar-ringfix/home-assistant/vimar-door-card.js`. (Without git: open
   `https://github.com/luigi-pi/vimar-doorbell-k40955-ha/blob/main/home-assistant/vimar-door-card.js`, press
   **Download raw file**.)
2. Keep the old one, then copy the new one into place (the SSH add-on, Samba or the File editor all work; with
   SSH):
   ```sh
   ssh root@<HA_IP> "cp /config/www/vimar-door-card.js /config/www/vimar-door-card.js.before"
   scp ~/vimar-ringfix/home-assistant/vimar-door-card.js root@<HA_IP>:/config/www/vimar-door-card.js
   ```
3. Make the apps load the new file instead of their cached one: Settings → Dashboards → ⋮ → Resources → click
   the entry → change the URL to `/local/vimar-door-card.js?v=4` → **Update**. (If it already says `?v=4`, use `?v=5`; any number the apps have not seen.)

## Step 2B - with HACS

1. HACS → **Vimar K40955 door card** → ⋮ → **Redownload** → choose the version **`main`** (or `v1.0.3`, if it is
   in the list; **not `v1.0.0`**, that is the old card) → **Download**.
2. Restart Home Assistant (**Settings → System →** power icon at the top right **→ Restart Home Assistant**).

If HACS offers only the old `v1.0.0`, copy the two files by hand instead (from the folder in step 2A):
```sh
scp ~/vimar-ringfix/custom_components/vimar_k40955/vimar-door-card.js ~/vimar-ringfix/custom_components/vimar_k40955/manifest.json root@<HA_IP>:/config/custom_components/vimar_k40955/
```
and restart Home Assistant. (The `manifest.json` carries the new version number, which is what makes the apps
load the new card file.)

## Step 3 - make the phone use it

1. Android: long-press the Home Assistant app icon → **App info → Force stop**, then open the app again.
2. If you want to be sure no old copy is cached: app → **Settings → Companion app → Troubleshooting → Reset
   frontend cache** (the wording depends on the app version).
3. Any PC browser: reload the page with **Ctrl+F5**.

## Step 4 - test it

1. Set **Vimar - log verbosity** to **DEBUG** for the test.
2. Phone, on Wi-Fi: open the door view, tap **Start video**, wait for the picture.
3. **Test A, the case 1.0.2 adds:** tap **Answer**, talk for a moment, then press the **power button** (screen
   off) and leave the phone alone until the **screen-off hang-up** ends the call (the automation *Vimar - hang up when the
   phone screen goes off* ends it; the Vimar status goes back to idle). If you disabled that automation, press
   **Hang up** on another device or wait for the 120 s limit instead. Wait 20 seconds.
   **Test B, the case 1.0.1 covers:** start the video, press **Hang up** and, **within 3 seconds, press the power
   button**. Wait 20 seconds.
4. **First, prove that the new card is the one the phone runs.** In the raw logs search `custom_components.vimar_k40955.card`. After you open
   the dashboard on the phone there must be a line
   ```
   custom_components.vimar_k40955.card   [… /app … visible] card 1.0.3 loaded
   ```
   If that line is **missing**, or the lines say `/browser` although it is the phone, the phone still runs an
   **older copy** of the card and nothing below can work: see
   [My phone still runs an old card](#my-phone-still-runs-an-old-card).
   Then check (after each test):
   - go2rtc: open `http://127.0.0.1:1984` **on the Home Assistant machine** (go2rtc listens only there since the
     security hardening, [docs/06](../06-security.md); from your PC: `ssh -L 1984:127.0.0.1:1984 <user>@<HA_IP>`, then
     `http://127.0.0.1:1984`), look at your Vimar stream: **no consumer** from the phone and no running producer.
   - **Settings → System → Logs → Show raw logs**, search `vimar`. You should see, in this order:
     ```
     # test A
     custom_components.vimar_k40955.card   [… /app … hidden] video closed: my HA call ended (idle)
     custom_components.vimar_k40955.card   [… /app … hidden] video closed while the page is hidden: stream released now (the 5 s timer would not run in the background)
     custom_components.vimar_k40955.camera [...] session end: go2rtc stopped the producer (SIGTERM): the last viewer left; ran …
     # test B
     custom_components.vimar_k40955.card   [… /app … hidden] video closed: button: …
     custom_components.vimar_k40955.card   [… /app … hidden] page hidden, no video open: stream released now (the 5 s timer would not run in the background)
     custom_components.vimar_k40955.camera [...] session end: go2rtc stopped the producer (SIGTERM): the last viewer left; ran …
     ```
     `/app` (not `/browser`) and the words `stream released now` prove that the new card is the one running. The
     indoor monitor is free again. (The `custom_components.vimar_k40955.card` DEBUG lines need the log verbosity from step 1.)
5. **Make sure nothing else changed** (the rest of the test):
   - Ring (or *Start video*) and tap the notification: the video starts as fast as before.
   - **Answer**: you hear the door and the door hears you. **Hang up** with the screen **on** and stay on the
     page: the stream ends after about 6 seconds, as before.
   - Start the video and **lock the screen without hanging up**: the video closes at once
     (`video closed: page hidden`), as before.
   - Answer, then lock the screen: the call video is kept (default), as before.
6. A minute later, go2rtc's page (as above) must again show **no consumer**.

## My phone still runs an old card

Symptom: the log has no `card 1.0.3 loaded` line, or the phone's lines say `/browser`. The phone's user agent
contains "Home Assistant/…", and only cards older than 1.0.1 label that as `browser`. The reason is almost always
that **two copies** of the card are installed and the **older one is loaded first** (the first copy to load wins,
the second is ignored without any message):

1. The **HACS / integration copy**: `/config/custom_components/vimar_k40955/vimar-door-card.js`. It is loaded on
   every page by the integration, with `?v=<version in manifest.json>`.
2. The **by-hand copy**: `/config/www/vimar-door-card.js`, listed in Settings → Dashboards → ⋮ → Resources.

Check, on the PC (replace `<HA_IP>`):

1. Open `http://<HA_IP>:8123/vimar_k40955/vimar-door-card.js` (integration copy) and
   `http://<HA_IP>:8123/local/vimar-door-card.js` (by-hand copy). In each, press **Ctrl+F** and search for
   `CARD_VERSION`. The page must show `'1.0.3'`. A copy that does not contain `CARD_VERSION` is the old one.
2. Fix it so that **only one** copy remains: update both to the new file (steps 2A and 2B), or remove the one you
   do not use (delete the Resources entry, or uninstall the integration in HACS).
3. Restart Home Assistant, force-stop the Home Assistant app, open the dashboard again and look for
   `card 1.0.3 loaded` in the log.
4. **The file on the server is right but the phone still shows no `card 1.0.3 loaded` line.** The app keeps its own
   cache of every card URL it has seen, and force-stop does not clear it; a changed `?v=` alone did not help in the
   one real case seen so far. Copy the file under a **new name** and point the resource at it. The app has never
   seen that URL, so it must fetch it:
   ```sh
   scp ~/vimar-ringfix/home-assistant/vimar-door-card.js root@<HA_IP>:/config/www/vimar-door-card-v103.js
   ```
   Settings → Dashboards → ⋮ → Resources → change the Vimar entry to `/local/vimar-door-card-v103.js` (only one
   Vimar entry may remain) → **Update**, force-stop the app, open the dashboard. (Windows: copy the file with Samba
   or the File editor under that name.) The card configuration (`type: custom:vimar-door-card`) does not change.
   Next time use another new name (`-v104`, …).

## Going back

- By hand: `ssh root@<HA_IP> "cp /config/www/vimar-door-card.js.before /config/www/vimar-door-card.js"`, set the
  resource URL back to `/local/vimar-door-card.js?v=6` (any number the apps have not seen), force-stop the app.
- HACS: Redownload `v1.0.0`, restart Home Assistant, force-stop the app.

If it ever happens anyway (a phone stays a consumer), **force-stop the Home Assistant app**: that always frees it.
If you want to help, keep the `custom_components.vimar_k40955.card` and `custom_components.vimar_k40955.camera` lines from the hang-up until `session end:`.

## How it works (for the curious)

Two places in `vimar-door-card.js` now call `ondisconnect()` of the WebRTC card's element:

- `_show()`, when the video area goes back to the placeholder (the call ended, the ring ended, you closed the
  video) **and the page is hidden**: it removes the element and releases it at once.
- `_visibility()`, when the page becomes hidden and **no video is open**, **if the element is detached** (still
  waiting for its 5 s timer).

`ondisconnect()` closes the WebSocket and the peer connection and stops the microphone track; calling it again
later, from the timer, does nothing, and showing the video again re-attaches the same element, which reconnects.
`_visibility()` already closed a **running** video at once. A video that is on screen is never detached, so it is
never touched by the new code.
