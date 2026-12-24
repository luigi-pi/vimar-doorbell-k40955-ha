# Update: the ring keeps its chime and its picture when something looks at the door camera

**Who needs this.** You, if with **Vimar - save a picture at every ring** switched **on**:

- the indoor chime stops after 3-4 seconds,
- the indoor monitor's screen goes black during the ring,
- and a "chime on the Hi-Fi" automation (or anything else that waits for the ring) does not run.

With the switch off none of this happens. The same cause can also show up when you open the door
card and close it again during a ring.

> **Status.** New. It is checked by the build (it must compile and start on an emulated monitor CPU),
> but it has not yet been confirmed on a real K40955. Step 6 is the test, and
> [Going back](#going-back) undoes everything in one minute. Please report what you see.

## What was wrong, in plain words

When the doorbell rings, Home Assistant asks the monitor for one camera picture. The monitor opens a
"video viewer" for it, and a second later the viewer is closed again. The monitor's own program then
tells the door bus *"viewer finished, camera off"* - and the door bus obeys, even though the monitor is
still ringing. The ring loses its camera and its sound.

## What this update changes

Only one program on the monitor is replaced: **`vimarbridge`**. It now holds back that one
"camera off" message **while the monitor is ringing** and sends it, unchanged, as soon as the ring or
call is over. The door bus gets exactly the same messages as before, only later.

Everything else stays as it is, on purpose:

| | |
|---|---|
| Home Assistant (package, card, go2rtc, `quii_lan.py`, the switch) | **nothing to change** - keep *save a picture at every ring* on |
| Opening the video, its speed, the audio, Answer, Hang up, the gate | untouched: these never go through the new code |
| Answering on the monitor, answering from the phone, a call in progress | untouched |
| The video when nobody rings | untouched |

The new code runs only in one situation: *the monitor is ringing and a video viewer leaves*.

## Before you start

- The intercom is unavailable for about **3 minutes** while the monitor restarts. Do it when no
  visitor is expected.
- You need the kit folder of your first installation (it holds your `bridge.conf`), a PC that can
  reach the monitor, and the commands you used in [step 3](../03-on-device.md#33-install).
- `<MONITOR_IP>` is the address of your monitor, as in the other steps.

## Step 1 - get the new programs

**Easiest, no tools:** download the kit zip.

- If a newer version is on the [Releases page](https://github.com/luigi-pi/vimar-doorbell-k40955-ha/releases),
  download `vimar-k40955-kit.zip` from there.
- Otherwise open the repository's **Actions** tab, click the latest run of *Build the kit* on the
  branch `main` (it must be green) and download the artifact `vimar-k40955-kit` at the bottom of the
  page (a free GitHub login is needed for this). What you download is a zip that contains
  `vimar-k40955-kit.zip`: unzip the outer one first.

Unzip the kit into a **new folder**. Then copy these two files from your *old* kit folder into the
**top of the new folder** (next to `build.sh`):

- `bridge.conf` (your MQTT settings),
- `broker.pem`, if you have one there (if not, the installer fetches it again).

**Or build it yourself** (to run only code you compiled): follow [building.md](../building.md), then do
the copy above.

## Step 2 - keep a copy of the working program

This copy stays on the monitor and lets you go back at any time.

```
ssh root@<MONITOR_IP> "cp -p /mntfs/vimarbridge/vimarbridge /mntfs/vimarbridge/vimarbridge.before-ring-fix && sync && ls -l /mntfs/vimarbridge/vimarbridge*"
```

The list must show both `vimarbridge` and `vimarbridge.before-ring-fix`, with the same size.
(The installer also makes a `vimarbridge.prev`, but it **overwrites that file on every run**; do not
rely on it if you install more than once.)

## Step 3 - install

In the **new** folder (the command is the one from [3.3](../03-on-device.md#33-install)):

**Windows**
```
python tools\vimar.py install <MONITOR_IP>
```
**Linux**
```sh
python3 tools/vimar.py install <MONITOR_IP>
```

It ends with `Installed. Restart the monitor to start everything`. It says *already installed* for
the parts that did not change (the Lua patch, the key lock); that is correct.

## Step 4 - restart the monitor

```
ssh root@<MONITOR_IP> reboot
```

Wait about 3 minutes.

## Step 5 - check that the new program runs

```
python tools\vimar.py status <MONITOR_IP>
```

(Linux: `python3 tools/vimar.py status <MONITOR_IP>`.) As in [3.4](../03-on-device.md#34-check) you want
to see `OK: mainapp behind the bridge`, `vimaraudio started` and three process numbers under
*running*.

Then confirm that the new bridge is the one on the monitor:

```
ssh root@<MONITOR_IP> "grep -c 'held back during the ring' /mntfs/vimarbridge/vimarbridge"
```

It must print **1**. `0` means the old program is still there: repeat step 3 with the *new* folder.

## Step 6 - test it

1. In Home Assistant switch **Vimar - save a picture at every ring** **on**.
2. Set **Vimar - log verbosity** to **INFO** (the default) or **DEBUG** for the test.
3. Press the doorbell outside and **do not answer**. You should see and hear:
   - the chime plays all the way, like with the switch off,
   - the indoor screen keeps showing the door camera during the ring,
   - the phone notification arrives at once and its picture follows after a few seconds,
   - your Hi-Fi chime automation runs,
   - when the ring is over the screen goes off as usual and the *"not answered"* notification appears.
4. Ring again and **tap the notification**: the video must start as quickly as before, and
   **Answer** gives two-way audio as before.
5. Ring again and answer **at the indoor monitor**: normal call.

In Home Assistant: **Settings → System → Logs → Show raw logs**, search for `custom_components.vimar_k40955.bridge`. In
step 3 you will see lines like:

```
mainapp: live session opened (40), state ringing
mainapp: 43 00 held back (monitor is ringing, a viewer left)
mainapp: live session closed (41) after 1 s, held back (monitor is ringing), state ringing
relay: ring over: replayed the viewer's 43 00 + 41 held back during the ring
```

The last line appears when the ring is over. That is the proof that the new code did its job.

## Going back

If anything is worse than before, put the old program back (about one minute plus the restart):

```
ssh root@<MONITOR_IP> "cd /mntfs/vimarbridge && cp -p vimarbridge.before-ring-fix vimarbridge && sync"
ssh root@<MONITOR_IP> reboot
```

Nothing else was changed on the monitor or in Home Assistant, so this is a complete undo. If you
want to help: before going back, set the log verbosity to **DEBUG**, ring once, and keep the
`custom_components.vimar_k40955.bridge` and `custom_components.vimar_k40955.camera` lines of that ring from *Show raw logs*.

## How it works (for the curious)

`vimarbridge` sits between the monitor's own program and the door-bus UART. While the call state is
*ringing* and the monitor's program closes a video session it had opened (`43 00` audio off, `41` camera
off), the bridge keeps these two messages instead of passing them on. When the state returns to *idle*
(the ring ended, or the call that followed it ended) it sends them once, unchanged - unless a new viewer
has opened meanwhile, whose own close will bring them. Messages are never invented and never dropped, so
the bus ends in the same state as before. The code is in [`on-device/vimarbridge.c`](../../on-device/vimarbridge.c)
(search for `ring_hold` and `defer_end`).
