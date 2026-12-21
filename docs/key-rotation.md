# The stream key changes by itself (SyncTime), and the key guard

**Symptom.** The video of the door card stops. The relay log (`custom_components.vimar_k40955.camera`) shows
`connected … live open sent` and then `NO REPLY to the live open`, and the session ends
with `never reached play`. The monitor's own screen and the ring/gate buttons keep working.

**Cause.** The monitor's own program (`mainapp`) keeps a due date, `SyncTime`, in
`/mntfs/wifi/npc_nts_client_config.ini` (`SyncInterval` = 604800 s = 7 days). When `mainapp`
**starts** and `SyncTime` has passed, it renews its secrets (`K1`, `K2`, `OLDK1`, `OLDTD`, `TD`,
`TD5`) and with them the 32-character **stream key**. It does this even with the internet blocked
(the monitor then talks only to its cloud *address*; the cloud never learns the new key, so a key fetched with
quii-helper is the *old* one). The monitor does **not** answer a live open encrypted with a key it no longer
uses, so the relay sees only a plain timeout. The key saved in Home Assistant is silently wrong.

Why the key lock did not prevent it: the key lock patches the renewal call of the *running* patched
`mainapp`. But at every boot the monitor first runs its **stock** `mainapp` for about 20 s, before
`boot.sh` swaps in the patched one, and a restart with an overdue `SyncTime` renews the key in that window.
(In the case that led to this page the last good video was 13 December, the ini was rewritten on 14 December;
whether it happened in the boot window or in a patched restart was not proven. The guard covers both.)

## The key guard (installed by `vimar.py install`)

`on-device/keyguard.sh`, called by `boot.sh` before **every** `mainapp` start (mainapp is stopped then):

1. If the key fields differ from the saved good state (`/mntfs/vimarbridge/ini.good`), it puts the saved
   `[SECRET]` section back, keeps the changed file as `ini.rotated`, and logs a **WARNING**.
2. If `SyncTime` is less than 2 days ahead, it moves it to *now + SyncInterval*, so no start finds it overdue.
3. It never stops the boot: a failure is logged as ERROR and `boot.sh` goes on. The rewritten file is checked
   (size, `[SECRET]` present, key fields as expected) before it replaces the original.

Everything appears in `/tmp/vb/boot.log` and, through `vimarlog`, in Home Assistant as `custom_components.vimar_k40955.supervisor`
(`key guard: …`). Switch it off with `touch /mntfs/vimarbridge/disable-keyguard`.

### Set it up once (video must work now)

```
python3 tools/vimar.py install <MONITOR_IP>           # copies keyguard.sh, boot.sh (reboot afterwards)
python3 tools/vimar.py keyguard <MONITOR_IP> --creds /path/to/stream_credentials.json
python3 tools/vimar.py status <MONITOR_IP>            # "key guard": saved=yes match=yes
```

`keyguard` first asks the monitor whether the key in the file is accepted (`quii_lan.py --probe`, no video).
Only a key that works gets its state saved, so a bad state is never saved as "good". Repeat it after you
deliberately fetch a new key.

## Check by hand whether the key is still good

```
python3 home-assistant/quii_lan.py <MONITOR_IP> stream_credentials.json --probe 5
```

| Exit | Meaning |
|---|---|
| 0 | play accepted: the key is good |
| 3 | no reply: key wrong or rotated (or monitor hung) |
| 4 | play rejected: key works, request refused |
| 5 | cannot connect / no setup answer |

## Manual recovery (if the key already changed and there is no good state)

The cloud cannot help (it still has the old key). Restore the monitor's old secrets from a backup taken
while video worked (`/mntfs/wifi/tdkcloud_backup.ini`, or a copy you made), **keeping the live `SyncTime`** (or
setting it ~7 days ahead), then stop `mainapp` and reboot via the HA *Reboot monitor* button (not
`ssh reboot` while the camera is on: the screen can stay black until a power cycle).

```
cp /mntfs/wifi/npc_nts_client_config.ini /mntfs/wifi/npc_nts_client_config.ini.rotated   # keep for forensics
# edit a copy: [SECRET] from the backup, SyncTime from the live file, then:
kill $(pidof interDebug) $(pidof mainapp); cp /tmp/ini.new /mntfs/wifi/npc_nts_client_config.ini; sync; reboot
```

Then run the `keyguard` step above. Do not set `TLS_VERIFY=false` for quii-helper unless you have no other way.

## Without the guard

Do not restart the stock `mainapp` (or reboot) after `SyncTime` has passed. `status` shows
`synctime=` (device clock, seconds) and `now=`.
