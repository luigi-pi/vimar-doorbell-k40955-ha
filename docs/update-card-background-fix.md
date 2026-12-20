# Update: the door card lets go of the video when the screen goes off right after Hang up

**Who needs this.** You, if you use the door card on an **Android phone** and, after pressing **Hang up**
(or closing the video), you switch the screen off or leave the app within a few seconds, and then:

- the phone stays in go2rtc's list of consumers (a WebRTC connection with the Home Assistant app's user agent)
  for minutes,
- the camera relay (`quii_lan.py`) keeps running and the **indoor monitor stays occupied**,
- only force-stopping the Home Assistant app frees it.

> **Status.** New. The change is small and was checked with a script against the real card file (nine cases:
> released only when the page is hidden, no video is open and the stream element is off screen; every other
> case behaves as before). It has not yet been tried on a phone: step 4 is that test, and
> [Going back](#going-back) undoes it.

## What was wrong, in plain words

When the video closes, the stock WebRTC card does not stop its stream at once. It waits **5 seconds** (a timer)
in case the video is started again. The Android app **freezes all timers** as soon as the screen goes off or the
app goes to the background. If that happens inside the 5 seconds, the timer never runs: the stream stays open
until the app is opened again or force-stopped. The card already closed the stream immediately when the screen
went off *during* a video, but not in these 5 seconds *after* one.

## What this update changes

Only the **card file** (`vimar-door-card.js`). When the page becomes hidden, no video is open, and the card's
stream element is no longer on screen, the card now closes that stream at once instead of waiting for the frozen
timer. It also names the phone `app` instead of `browser` in the log lines (cosmetic).

Nothing else is touched, on purpose:

| | |
|---|---|
| The monitor programs (`vimarbridge`, `vimaraudio`), the ring fix | untouched |
| go2rtc, `quii_lan.py`, the MQTT package, scripts | untouched |
| Starting the video, its speed, Answer, talk-back, Hang up with the screen on | untouched: the new code runs only while the page is **hidden** and no video is open |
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
   the entry → change the URL to `/local/vimar-door-card.js?v=2` → **Update**. (Next time use `?v=3`, and so on.)

## Step 2B - with HACS

1. HACS → **Vimar K40955 door card** → ⋮ → **Redownload** → choose the version **`main`** (or `v1.0.1`, if it is
   in the list) → **Download**.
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
3. **The case this update fixes:** press **Hang up** (or close the video) and, **within 3 seconds, press the
   power button** (screen off). Wait 20 seconds.
4. Check:
   - go2rtc: open `http://<HA_IP>:1984`, look at your Vimar stream: **no consumer** from the phone and no
     running producer.
   - **Settings → System → Logs → Show raw logs**, search `vimar`. You should see, in this order:
     ```
     vimar.card   [… /app … hidden] video closed: button: …
     vimar.card   [… /app … hidden] page hidden, no video open: stream released now (the 5 s timer would not run in the background)
     vimar.camera [...] session end: go2rtc stopped the producer (SIGTERM): the last viewer left; ran …
     ```
     `/app` (not `/browser`) and the words `stream released now` prove that the new card is the one running. The
     indoor monitor is free again.
5. **Make sure nothing else changed** (the rest of the test):
   - Ring (or *Start video*) and tap the notification: the video starts as fast as before.
   - **Answer**: you hear the door and the door hears you. **Hang up** with the screen **on** and stay on the
     page: the stream ends after about 6 seconds, as before.
   - Start the video and **lock the screen without hanging up**: the video closes at once
     (`video closed: page hidden`), as before.
   - Answer, then lock the screen: the call video is kept (default), as before.
6. A minute later, `http://<HA_IP>:1984` must again show **no consumer**.

## Going back

- By hand: `ssh root@<HA_IP> "cp /config/www/vimar-door-card.js.before /config/www/vimar-door-card.js"`, set the
  resource URL back to `/local/vimar-door-card.js?v=3` (any number the apps have not seen), force-stop the app.
- HACS: Redownload `v1.0.0`, restart Home Assistant, force-stop the app.

If it ever happens anyway (a phone stays a consumer), **force-stop the Home Assistant app**: that always frees it.
If you want to help, keep the `vimar.card` and `vimar.camera` lines from the hang-up until `session end:`.

## How it works (for the curious)

`_visibility()` in `vimar-door-card.js` runs when the page is shown or hidden. It already closed a **running**
video immediately. Now, when the page is hidden and **no video is open**, it also calls `ondisconnect()` of the
WebRTC card's element **if that element is detached from the page** (that is the element still waiting for its
5 s timer). `ondisconnect()` closes the WebSocket and the peer connection and stops the microphone track; calling
it again later, from the timer, does nothing. A video that is on screen is never detached, so it is never touched.
