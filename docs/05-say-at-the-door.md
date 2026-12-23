# 5. Say something at the door from Home Assistant

`vimar_k40955.say` plays a text (text-to-speech) or any audio file on the speaker of the **outdoor unit**, for example
from an automation. **Nothing changes on the monitor**: it uses the talk-back endpoint that `vimaraudio` already
offers (RTSP, port 8554, track 1). Home Assistant does all the work: text-to-speech, format conversion (ffmpeg to
A-law 8 kHz mono), volume.

## What it does, in order
1. Makes the audio first (so a failure never opens the door line for nothing).
2. Refuses if the door is busy: call state must be `idle` (not ringing, no call, nobody watching).
3. Publishes `answer_remote` (the same command as the card's Answer), waits for `answered_HA`.
4. Connects to `<monitor>:8554`, plays in real time, disconnects.
5. Publishes `end_remote` (only if the call is still the one it opened), also after an error.

While it runs, the call state is `answered_HA` and `input_text.vimar_call_owner` is `announcement` (if you use the
package), so the ring/answer automations and the "phone screen off" hang-up leave it alone.

## Install
1. Install or update the integration (HACS, the release that contains this action), restart Home Assistant.
2. Settings → Devices & services → Vimar K40955 door card → Configure: enter the **monitor IP**
   (or give `host:` in every call).
3. Needs: the MQTT package of step 4 (call-state sensor), `ffmpeg` in Home Assistant (included in HA OS / Container),
   a text-to-speech integration if you use `message` (Piper, Google, ...). For `media:` with a local file, put its
   folder in `allowlist_external_dirs`; for a URL, put its address in `allowlist_external_urls` (both under
   `homeassistant:` in `configuration.yaml`, see [06](06-security.md#the-say-action)).

## Use
```yaml
action: vimar_k40955.say
data:
  message: "Please leave the parcel at the gate."
  language: en              # optional
  tts_entity_id: tts.piper  # optional
  volume: 1.0               # optional
  lead_in: 2                # optional, seconds of silence before the sound
```
`media: /config/www/gong.mp3` or `media: http://homeassistant.local:8123/local/gong.mp3` instead of `message` plays a
file (an absolute path or an `http(s)` URL; nothing else is accepted, and both must be on the allow lists above). Developer tools → Actions is the
easiest first test. The action returns when the sound is over (up to 100 s; the bridge ends remote calls at 120 s).

## Limits (by design)
- **One voice at a time, and not during a call.** The monitor accepts one RTSP client; the newest wins. That is why
  the service waits for `idle` instead of joining a call. Use the card to talk during a call.
- **The speaker needs 0.2 - 3 s to start** after the call audio opens (`vimaraudio` drops the first chunks). The
  default `lead_in` of 2 s covers it; if the start of your sentence is cut, raise it.
- The outdoor speaker only works while the call audio is on, so the door line is opened and closed for each
  announcement.

## If it does not work
| Message (HA log / error) | Meaning |
|---|---|
| `the door is busy (call state is '...')` | ring, call or a viewer; try again when idle |
| `the monitor did not open the call audio` | `answer_remote` had no effect: check `/tmp/vb/bridge.log` on the monitor |
| `cannot connect ... is vimaraudio running?` | no helper on 8554, or the connection comes from another IP than the one allowed: `vimaraudio` accepts only the address `ha_ip=` in `/mntfs/vimarbridge/media.conf` (the address Home Assistant connects *from*; a container or VM with another source address is rejected, `reject RTSP peer` in the audio log) |
| `refused SETUP/PLAY with 455 / 461` | the helper did not accept the request, see `/tmp/vb/audio.log` |
| `ffmpeg could not convert` | the text-to-speech output or the file is unreadable by ffmpeg |
| plays, nothing at the door | `ssh vimar`, `tail -f /tmp/vb/audio.log`: look for `gate: ... open=1`, `AO talkback active` and `ao_slots` > 0. `open=0` with `state=0` means the bridge did not turn the call audio on (see `/tmp/vb/bridge.log`) |
| sound very quiet, no talk-back at all | the helper counts a source as speaking only above a peak of 600 (of 32768): raise `volume` |

The client also runs alone, to test without the service (open the call audio first, e.g. with the card or
`mqtt.publish` to `vimar/k40955/cmd/answer_remote`, and close the card's video):

    python3 custom_components/vimar_k40955/talk.py <monitor_ip> message.wav --debug

Offline tests (no monitor): `python3 -m unittest tests.test_talk_mock -v`.


## Implement and test, step by step (Debian)

The work is on the branch `send_audio` (based on the tag `v1.0.3`). Nothing on the monitor changes, so steps 1-3 need
no monitor and no Home Assistant.

### 1. Get the branch
```bash
sudo apt install -y git ffmpeg python3
git clone https://github.com/luigi-pi/vimar-doorbell-k40955-ha.git
cd vimar-doorbell-k40955-ha
git fetch origin send_audio && git checkout send_audio
git log --oneline -2          # the top commit is "Add vimar_k40955.say ..."
```

### 2. Offline test (mock monitor, no hardware)
```bash
python3 -m unittest tests.test_talk_mock -v
```
Expected: 4 tests, `OK`. It starts a fake `vimaraudio` (RTSP over TCP, as on the monitor), converts a test tone with
ffmpeg and plays it in real time. If it fails with `ffmpeg`-related errors, check `ffmpeg -version`.

### 3. Same checks as CI
```bash
python3 -m py_compile custom_components/vimar_k40955/*.py
cmp home-assistant/vimar-door-card.js custom_components/vimar_k40955/vimar-door-card.js
```

### 4. Check the monitor side (no change, only look)
From the Debian machine that has SSH access to the monitor (`ssh vimar` or `ssh root@<MONITOR_IP>`, see [3](03-on-device.md)):
```bash
ssh vimar 'pidof vimaraudio && cat /mntfs/vimarbridge/media.conf; tail -n 5 /tmp/vb/audio.log'
```
You need a `vimaraudio` process and `ha_ip=<address of the machine that runs Home Assistant>`. If it is missing or
different, correct `ha_ip=` in `media.conf` (the installer of [3](03-on-device.md) writes it) and reboot the monitor; the
feature cannot work without it. The `vimaraudio started` line of the status check in 3.4 is the same test.
Also check that the call state is `idle`: Home Assistant → Developer tools → States → `sensor.vimar_k40955_call_state`.

### 5. Test the client alone against the real monitor (before touching Home Assistant)
Run it **on the Home Assistant host** (or any machine whose address is the `ha_ip`), because the monitor only accepts
that address. First open the call audio the way the card does, from a shell with an MQTT client:
```bash
sudo apt install -y mosquitto-clients
mosquitto_pub -h <broker> -u <user> -P <pass> -t vimar/k40955/cmd/answer_remote -m PRESS
# state becomes answered_HA; the bridge ends the call by itself after 120 s
ffmpeg -f lavfi -i "sine=frequency=800:duration=2" -ar 22050 /tmp/beep.wav -y
python3 custom_components/vimar_k40955/talk.py <monitor_ip> /tmp/beep.wav --debug
mosquitto_pub -h <broker> -u <user> -P <pass> -t vimar/k40955/cmd/end_remote -m PRESS
```
Expected: you hear the beep at the outdoor unit after about 2 s. The debug output shows `DESCRIBE`, two `SETUP`,
`PLAY` and `TEARDOWN`, all `200`. Add `--lead 3` if the beginning is cut off.

### 6. Install in Home Assistant
1. Copy the integration folder to the HA config (a Debian host running HA Container / Core; for HA OS use the Samba or
   SSH add-on):
   ```bash
   rsync -a custom_components/vimar_k40955/ <ha_config>/custom_components/vimar_k40955/
   ```
2. Restart Home Assistant (a full restart, not only a reload).
3. Settings → Devices & services → **Vimar K40955 door card** → Configure → enter the **monitor IP** → Submit.
4. Check Settings → System → Logs for errors of `vimar_k40955`. The action `vimar_k40955.say` must exist in
   Developer tools → Actions.

### 7. Test the action
In Developer tools → Actions (YAML mode):
```yaml
action: vimar_k40955.say
data:
  media: /config/www/gong.mp3        # any short mp3/wav; folder must be in allowlist_external_dirs
```
then the text-to-speech version:
```yaml
action: vimar_k40955.say
data:
  message: "Test. Please wait, I am coming."
  language: en
```
Expected: `sensor.vimar_k40955_call_state` goes `idle` → `answered_HA` → `idle`, you hear the sound at the outdoor unit,
the action returns when it is over. Try it once while the door is ringing: it must refuse with `the door is busy`.

For more detail, in `configuration.yaml`:
```yaml
logger:
  logs:
    custom_components.vimar_k40955: debug
```

### 8. Use it in an automation
```yaml
automation:
  - alias: Door: say hello when someone rings and nobody is home
    trigger:
      - platform: state
        entity_id: sensor.vimar_k40955_call_state
        to: ringing
    condition:
      - condition: state
        entity_id: person.me          # your own person entity
        state: not_home
    action:
      - wait_template: "{{ is_state('sensor.vimar_k40955_call_state', 'idle') }}"
        timeout: "00:02:00"
        continue_on_timeout: false
      - action: vimar_k40955.say
        data:
          message: "Nobody can come to the door right now. Please leave the parcel at the gate."
```
(The action refuses while the door is ringing or in a call, so the automation waits for `idle` first.)

### 9. Go back
Remove the folder's new files or `git checkout v1.0.3` and copy `custom_components/vimar_k40955` again. The monitor
was never changed.
