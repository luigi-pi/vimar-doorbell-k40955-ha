# Update: security hardening

**Who needs this.** Everyone who already runs the kit. The update closes the points of
[06 — Security](../06-security.md). Part of it is code (a new `vimarbridge` and `vimaraudio` on the monitor, a new HACS
package, a new `tools/vimar.py`), part is settings that only you can change (go2rtc, the broker's access list,
secret webhook names).

> **Status.** New. The code is covered by tests that run on a PC and in the build (the bridge's command handling,
> the audio helper's parser, the `say` checks, the recovery flow, the broker access list against a real Mosquitto, the
> kit tools), and the programs build for the monitor's CPU. **None of it has been run on a real K40955 yet.** Step 6
> is that test, and [Going back](#going-back) undoes every part. The commands below are for a Debian/Ubuntu PC.

## What changes

| Part | What changes for you |
|---|---|
| `vimarbridge` (monitor) | ignores a command that comes **retained**; nothing else changes. `log_level` still works retained |
| `vimaraudio` (monitor) | reads only the request head for `Content-Length` (no visible change) |
| HACS package, `vimar_k40955.say` | `media:` URLs must be on `allowlist_external_urls`, paths on `allowlist_external_dirs`; the `host:` field cannot point the client at another machine |
| `tools/vimar.py` | checks `dist` against `dist/SHA256SUMS`; `serve` binds only the monitor-facing address and serves only the monitor; the first SSH connection to an address shows its fingerprint and asks you; new `webhook-ids` command; credential files are private from the first byte |
| `go2rtc.example.yaml` | `api` and `rtsp` listen on `127.0.0.1` |
| By hand | broker access list ([06](../06-security.md#broker-login)), secret webhook names, go2rtc settings |

## Before you start

- The intercom is unavailable for about **3 minutes** (restart of the monitor). Do it when no visitor is expected.
- Keep your old kit folder (it holds `bridge.conf` and `broker.pem`).
- On the PC: `sudo apt install mosquitto-clients nmap`.
- Copy your `/config/go2rtc.yaml`, your `vimar_doorbell.yaml` and the Mosquitto add-on configuration somewhere
  safe first (Home Assistant: *Settings → System → Backups* makes a full backup).

## Step 1 — get the new kit

As in [the ring-fix update](update-ring-fix.md#step-1---get-the-new-programs): download `vimar-k40955-kit.zip` from
the Releases page (or the green *Build the kit* run of this branch), unzip it into a **new folder** and copy
`bridge.conf` and `broker.pem` from the old folder into it. Check the download:

```sh
sha256sum -c vimar-k40955-kit.zip.sha256
```

## Step 2 — keep a copy of the working programs

```sh
ssh root@<MONITOR_IP> "cd /mntfs/vimarbridge && cp -p vimarbridge vimarbridge.before-security && cp -p vimaraudio vimaraudio.before-security && sync && ls -l vimarbridge* vimaraudio*"
```

The list must show both pairs with equal sizes.

## Step 3 — install

In the **new** folder:

```sh
python3 tools/vimar.py install <MONITOR_IP>
```

New things you will see: a warning if `dist/SHA256SUMS` is missing (use the `dist` folder of the kit); and, if this PC
has never connected to that address, the monitor's **SSH fingerprint** with the question *Type yes if it is the same*.
Your PC knows the monitor from the first installation, so you are normally not asked. If you are (new PC, new address),
compare with the fingerprint that the monitor printed when you rooted it ([root guide, step 3](../02-root-and-backup.md)),
or read it on the monitor's serial console:

```sh
/mntfs/dropbear/dropbearmulti dropbearkey -y -f /mntfs/dropbear/dropbear_ed25519_host_key | grep -i fingerprint
```

## Step 4 — restart and check

```sh
ssh root@<MONITOR_IP> reboot
```

After about 3 minutes:

```sh
python3 tools/vimar.py status <MONITOR_IP>
ssh root@<MONITOR_IP> "grep -c 'ignored retained command' /mntfs/vimarbridge/vimarbridge"
```

`status` as before (`OK: mainapp behind the bridge`, `vimaraudio started`, three process numbers); the second command
must print **1** (`0` means the old program is still there: repeat step 3 with the new folder).

## Step 5 — Home Assistant

1. **HACS:** update *Vimar K40955 door card* to the new release (pick the version tag), restart Home Assistant.
2. **go2rtc.** Merge the `api:` and `rtsp:` lines of the new
   [`go2rtc.example.yaml`](../../home-assistant/go2rtc.example.yaml) into `/config/go2rtc.yaml`, restart Home Assistant,
   and change the Generic Camera's still image URL to `http://127.0.0.1:1984/api/frame.jpeg?src=vimar_k40955`
   (Settings → Devices & services → Generic Camera → Configure). If go2rtc is not on the Home Assistant machine,
   read [06](../06-security.md#go2rtc) first.
3. **Webhooks.** On the machine where your files are (or after copying them to the PC):

   ```sh
   mkdir -p /config/backup-before-webhooks && cp /config/packages/vimar_doorbell.yaml /config/go2rtc.yaml /config/backup-before-webhooks/
   python3 tools/vimar.py webhook-ids /config/packages/vimar_doorbell.yaml /config/go2rtc.yaml
   ```

   Restart Home Assistant. Both files get the same random suffix, and nothing else in them changes.
4. **`say` action.** If you use `media:`: add the folders to `allowlist_external_dirs` and the URL prefixes to
   `allowlist_external_urls` in `configuration.yaml`, restart.
5. **Broker access list (optional; on the Home Assistant add-on it did not take effect for Home Assistant users, see [06](../06-security.md#broker-login)).** Follow the steps at the top of
   [`mosquitto-accesscontrollist.example`](../../home-assistant/mosquitto-accesscontrollist.example). Write the blocks
   for **all** your MQTT users first. Then restart the Mosquitto add-on and check that your other devices still work.

## Step 6 — test it

**a) Ring, gate, answer** (nothing should be different): ring, answer at the phone, hang up; press **Open gate** in
Home Assistant while someone is at the door or with the gate safe to open.

**b) A retained command is ignored.** Use a harmless command, never `open_gate`. Publish *End remote call*
**retained**, as Home Assistant (not as the monitor's login): *Settings → Devices & services → MQTT → Configure →
Publish a packet*, topic `vimar/k40955/cmd/end_remote`, payload `PRESS`, switch **Retain** on. Or from the PC, if
your broker also has the plain port 1883 open:

```sh
mosquitto_pub -h <HA_IP> -p 1883 -u <ha user> -P '<password>' -r -t vimar/k40955/cmd/end_remote -m PRESS
```

Then restart the monitor, so that the bridge subscribes again and the broker hands the stored message over:

```sh
ssh root@<MONITOR_IP> reboot
```

After the restart:

```sh
ssh root@<MONITOR_IP> "grep -i 'retained' /tmp/vb/bridge.log"
```

You must see `ignored retained command end_remote`, and no `mqtt: command end_remote` line from the start-up. **Then
remove the stored message**, otherwise it stays on the broker (same dialog with an **empty payload** and *Retain* on,
or):

```sh
mosquitto_pub -h <HA_IP> -p 1883 -u <ha user> -P '<password>' -r -n -t vimar/k40955/cmd/end_remote
```

A normal press of the buttons in Home Assistant (not retained) must still work: press *Hang up* during a call.

**c) The access list** (if you did 5.5): the monitor's own login must not be able to press a button. If nothing is printed, the list is not enforced: take it out again.

```sh
mosquitto_pub -h <HA_IP> -p 8883 --cafile broker.pem --insecure -u vimar -P '<password>' -V mqttv5 -q 1 \
  -t vimar/k40955/cmd/end_remote -m PRESS
```

It must print `Publish 1 failed: Not authorized`. And the monitor must still come up: `python3 tools/vimar.py status
<MONITOR_IP>` shows it connected, and the entities in Home Assistant are *available*.

**d) go2rtc is closed to the network** (from another PC, not Home Assistant):

```sh
nmap -Pn -p 1984,8554,8555 <HA_IP>
```

1984 and 8554 `closed` or `filtered`, 8555 may be `open`. The door card must still show video and give sound.

**e) `say`.** In *Developer tools → Actions*:

- `vimar_k40955.say` with `message: "Test"`: plays at the door as before.
- with `media: /etc/passwd`: refused (*is not allowed: add its folder to allowlist_external_dirs*).
- with `media: http://example.org/a.mp3`: refused (*add its address to allowlist_external_urls*).
- with `media: "concat:/config/www/a.mp3|/config/www/b.mp3"`: refused (*media must be an absolute file path or an
  http(s) URL*).
- with `host: 192.168.1.99` while the monitor IP is set in the options: refused (*differs from the monitor IP*).
- with a file or URL that **is** on your lists: plays.

**f) The monitor on the network** (from another PC):

```sh
nmap -Pn -p 22,8554,34567 <MONITOR_IP>
ssh -o PubkeyAuthentication=no -o PreferredAuthentications=password root@<MONITOR_IP>   # Permission denied
```

## Going back

| Part | How |
|---|---|
| Monitor programs | `ssh root@<MONITOR_IP> "cd /mntfs/vimarbridge && cp -p vimarbridge.before-security vimarbridge && cp -p vimaraudio.before-security vimaraudio && sync && reboot"` |
| HACS package | *Redownload* the previous version |
| go2rtc | take the two `listen:` lines out, restart Home Assistant, put the old Generic Camera URL back |
| Webhooks | put your copies of the two files back (the old names work again after a restart) |
| Access list | in the Mosquitto add-on set `customize: active: false`, restart it |
