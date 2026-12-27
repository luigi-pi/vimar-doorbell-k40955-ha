# Update: WebRTC / MSE video transport in the integration options (card 1.0.6)

**Who needs this.** You, if the video works at home but only shows the loading spinner on some mobile networks
(for example abroad). The cause is the phone's network, not your setup: see
[4.9 Away from home](../04-home-assistant.md#49-away-from-home-remote-access). The option lets you change the
video transport without a VPN and without opening a port. It replaces the switch under the video of card 1.0.5.

> **Status.** Card and integration **1.0.6**. Logic tested with `tests/test_card_mode.mjs` (run by the build).
> **Not yet tried on a real phone**: the options dialog, and the MSE stream itself (go2rtc to the browser), which is
> the stock WebRTC card's.

## What changes

The **card file** and the **integration** (`config_flow.py`, `__init__.py`, translations, version). The options dialog
(cogwheel) gets a new field **Video transport in the door card**:

- **WebRTC** (default): video, door audio and microphone (talk-back).
- **MSE**: video and door audio only. **No microphone: you cannot talk to the door.** The card says so under the video.

The option is for **all phones** (not per device). Nothing changes on the monitor, in the bridge, in go2rtc. The
integration only publishes the state `sensor.vimar_k40955_video_mode`. Optional card key: `mode: mse` or
`mode: webrtc` overrides the option for that card.

## Install

1. **HACS:** update *Vimar K40955 door card* to 1.0.6 (needs a published release `v1.0.6`) and **restart Home
   Assistant** (the integration changed). **By hand:** copy `custom_components/vimar_k40955/` and keep only **one**
   copy of the card loaded (see [the old-card checks](update-card-background-fix.md#my-phone-still-runs-an-old-card)).
2. Force-stop the Home Assistant app and open the dashboard. The log must show `card 1.0.6 loaded`. If it does not,
   the app is still running an old cached copy: follow step 4 of the checks linked above (a new file name).
3. *Settings > Devices & services > Vimar K40955 > cogwheel (Configure)*: the field is there.

## Test

1. Select **MSE**, submit. The log shows `video transport option: webrtc (...)` from the integration (it reloads).
2. Reload the dashboard, tap **Start video**: video and door audio play, no microphone button, the note is shown.
   The card log shows `video transport option: webrtc -> mse`.
3. Change it back to **WebRTC** while the video plays: the video keeps running and the card says the change applies
   from the next start. Close and start the video: WebRTC.

## Going back

Put the previous card file and version back. The extra option is ignored by the old integration.
