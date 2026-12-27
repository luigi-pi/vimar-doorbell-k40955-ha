# Update: WebRTC / MSE switch in the door card (card 1.0.5)

**Who needs this.** You, if the video works at home but only shows the loading spinner on some mobile networks
(for example abroad). The cause is the phone's network, not your setup: see
[4.9 Away from home](../04-home-assistant.md#49-away-from-home-remote-access). The new switch lets you change the
video transport on the phone, without a VPN and without opening a port.

> **Status.** Card **1.0.5**. Checked with a script in a real browser against the card file (33 cases, with a stand-in
> for the WebRTC card) and with a node test of the logic (`tests/test_card_mode.mjs`, run by the build). **Not yet
> tried on a real phone on a mobile network**: the MSE stream itself (go2rtc to the browser) is the stock WebRTC
> card's, which this card only configures.

## What changes

Only the **card file** (`vimar-door-card.js`; HACS or by hand) and the version number in the integration's
`manifest.json`. A small switch appears under the video:

- **WebRTC** (default): video, door audio and microphone (talk-back).
- **MSE**: video and door audio only. **No microphone: you cannot talk to the door.** The card says so under the switch.

The choice is kept on that device. Nothing changes on the monitor, in the bridge, in go2rtc or in Home Assistant's
configuration. Optional card keys: `mode: mse` (starting value), `mode_switch: false` (hide the switch).

## Install

1. **HACS:** update *Vimar K40955 door card* to 1.0.5 and restart Home Assistant. **By hand:** copy
   `home-assistant/vimar-door-card.js` to `/config/www/` and keep only **one** copy of the card loaded (see
   [the old-card checks](update-card-background-fix.md#my-phone-still-runs-an-old-card)).
2. Force-stop the Home Assistant app and open the dashboard. The log must show `card 1.0.5 loaded`. If it does not,
   the app is still running an old cached copy: follow step 4 of the checks linked above (a new file name).
3. Open the door card: the **WebRTC | MSE** switch is under the video.

## Test

1. On the phone, tap **MSE**. The note about the microphone appears. Tap **Start video**: video and door audio play,
   there is no microphone button. The log shows `video mode webrtc -> mse (switch)` and `video opened`.
2. Tap **WebRTC** while the video plays: the video closes (`video closed: video mode switched to webrtc`), tap
   **Start video** again.
3. Answer a call from Home Assistant and tap **MSE** during it: the video keeps running and the card says the new
   transport applies from the next start.

## Going back

Put the previous card file back (and the previous version in HACS). The stored choice is only a value in the
phone's browser storage and is ignored by the old card.
