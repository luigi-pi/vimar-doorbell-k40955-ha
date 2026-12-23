#!/bin/sh
# keyguard - stops the monitor from silently losing the video stream key (docs/key-rotation.md).
#
# Why: the monitor's own program (mainapp) keeps a "SyncTime" in /mntfs/wifi/npc_nts_client_config.ini.
# When SyncTime has passed and mainapp (re)starts, it rewrites its secrets (K1, K2, OLDK1, OLDTD, TD, TD5): the
# stream key changes, the key saved in Home Assistant is no longer accepted and the video stops (the live open is
# simply not answered). The key lock (a patched mainapp) only covers the patched program; at every boot the
# monitor first runs its stock mainapp for about 20 s before boot.sh swaps the patched one in.
#
# What: boot.sh calls "keyguard.sh apply" just before every mainapp start (mainapp is stopped at that moment):
#   - if the key fields differ from the saved state (ini.good), the saved [SECRET] section is put back and a
#     WARNING is logged (boot.log, and Home Assistant as vimar.supervisor);
#   - if SyncTime is less than 2 days ahead it is moved to now + SyncInterval (what mainapp itself would write),
#     so that no restart finds it overdue.
#
#   keyguard.sh snapshot   save the current key state as ini.good (do this when the video works:
#                          python3 tools/vimar.py keyguard <monitor> tests the key first)
#   keyguard.sh apply      the boot.sh step described above (prints "LEVEL message" lines)
#   keyguard.sh status     key=value lines (used by tools/vimar.py status / keyguard)
#
# Switch off: touch /mntfs/vimarbridge/disable-keyguard. Nothing here touches the rootfs or the flash outside
# /mntfs. KG_INI / KG_DIR / KG_NOW exist only for tests.
INI=${KG_INI:-/mntfs/wifi/npc_nts_client_config.ini}
D=${KG_DIR:-/mntfs/vimarbridge}
GOOD=$D/ini.good
KEYS="K1 K2 OLDK1 OLDTD TD TD5"     # the fields that changed together when the monitor rotated its key
MIN_CLOCK=1577836800                # 2020-01-01: an earlier clock is not set yet
MARGIN=172800                       # keep SyncTime at least 2 days ahead
DEFAULT_INTERVAL=604800             # 7 days, as mainapp uses
CR=$(printf '\r')

say() { printf '%s %s\n' "$1" "$2"; }
now_s() { if [ -n "$KG_NOW" ]; then echo "$KG_NOW"; else date +%s; fi; }

# kg_section FILE: the lines of the [SECRET] section (no header), as they are
kg_section() {
    ins=0
    while IFS= read -r kl || [ -n "$kl" ]; do
        case $kl in
            "[SECRET]"*) ins=1; continue ;;
            "["*) ins=0; continue ;;
        esac
        [ "$ins" = 1 ] && printf '%s\n' "$kl"
    done < "$1"
    return 0
}

# kg_get FILE KEY: value of KEY in [SECRET] (without a trailing CR)
kg_get() { kg_section "$1" | tr -d '\r' | sed -n "s/^$2=//p" | head -n 1; }

# kg_keysig FILE: the key fields of FILE, one per line (only ever compared, never printed)
kg_keysig() { for k in $KEYS; do printf '%s=%s\n' "$k" "$(kg_get "$1" "$k")"; done; }

# kg_emit_secret GOOD NEWSYNC: the [SECRET] lines of GOOD with SyncTime replaced
kg_emit_secret() {
    ins=0
    while IFS= read -r el || [ -n "$el" ]; do
        case $el in
            "[SECRET]"*) ins=1; continue ;;
            "["*) ins=0; continue ;;
        esac
        [ "$ins" = 1 ] || continue
        case $el in
            SyncTime=*) eol=; case $el in *"$CR") eol=$CR ;; esac; printf 'SyncTime=%s%s\n' "$2" "$eol" ;;
            *) printf '%s\n' "$el" ;;
        esac
    done < "$1"
    return 0
}

# kg_rewrite merge|sync GOOD LIVE NEWSYNC > OUT
#   merge: [SECRET] from GOOD (SyncTime = NEWSYNC), every other section from LIVE
#   sync:  LIVE unchanged except the SyncTime line (= NEWSYNC)
kg_rewrite() {
    mode=$1; good=$2; live=$3; ns=$4; sec=0
    while IFS= read -r rl || [ -n "$rl" ]; do
        case $rl in
            "[SECRET]"*)
                printf '%s\n' "$rl"; sec=1
                [ "$mode" = merge ] && kg_emit_secret "$good" "$ns"
                continue ;;
            "["*) sec=0 ;;
        esac
        if [ "$sec" = 1 ]; then
            [ "$mode" = merge ] && continue
            case $rl in
                SyncTime=*) eol=; case $rl in *"$CR") eol=$CR ;; esac; printf 'SyncTime=%s%s\n' "$ns" "$eol"; continue ;;
            esac
        fi
        printf '%s\n' "$rl"
    done < "$live"
    return 0
}

# kg_interval: SyncInterval of the live file, or the default
kg_interval() {
    iv=$(kg_get "$INI" SyncInterval)
    case $iv in ""|*[!0-9]*) iv=$DEFAULT_INTERVAL ;; esac
    [ "$iv" -ge 3600 ] 2>/dev/null || iv=$DEFAULT_INTERVAL
    echo "$iv"
}

kg_apply() {
    [ -e "$D/disable-keyguard" ] && { say INFO "switched off (disable-keyguard)"; return 0; }
    [ -f "$INI" ] || { say WARNING "$INI not found: nothing to guard"; return 0; }
    now=$(now_s)
    case $now in ""|*[!0-9]*) say WARNING "no usable clock: skipped"; return 0 ;; esac
    [ "$now" -ge "$MIN_CLOCK" ] || { say INFO "clock not set yet: skipped"; return 0; }
    st=$(kg_get "$INI" SyncTime)
    case $st in ""|*[!0-9]*) say WARNING "SyncTime not readable in $INI: skipped"; return 0 ;; esac

    rotated=0
    if [ -f "$GOOD" ]; then
        [ "$(kg_keysig "$INI")" = "$(kg_keysig "$GOOD")" ] || rotated=1
    else
        say INFO "no saved key state yet (run: python3 tools/vimar.py keyguard <monitor> once the video works)"
    fi
    newst=$st
    if [ "$st" -lt $((now + MARGIN)) ]; then newst=$((now + $(kg_interval))); fi

    if [ "$rotated" = 0 ] && [ "$newst" = "$st" ]; then
        say INFO "stream key unchanged, SyncTime $(( (st - now) / 86400 )) days ahead"
        return 0
    fi

    tmp=$INI.kg
    if [ "$rotated" = 1 ]; then
        say WARNING "the monitor changed its stream key since the saved state (SyncTime had passed while a stock mainapp ran): restoring the saved key"
        cp -p "$INI" "$D/ini.rotated" 2>/dev/null && chmod 600 "$D/ini.rotated" && say INFO "the changed file is kept as $D/ini.rotated"
        kg_rewrite merge "$GOOD" "$INI" "$newst" > "$tmp"
    else
        say WARNING "SyncTime ($st) is overdue or less than 2 days ahead: moving it to $newst"
        kg_rewrite sync "$GOOD" "$INI" "$newst" > "$tmp"
    fi
    # never install a file that does not look right
    osz=$(wc -c < "$INI"); nsz=$(wc -c < "$tmp")
    if [ "$nsz" -lt $((osz / 2)) ] || [ "$nsz" -gt $((osz * 2 + 64)) ] \
       || ! grep -q '^\[SECRET\]' "$tmp" || [ "$(kg_get "$tmp" SyncTime)" != "$newst" ] \
       || { [ "$rotated" = 1 ] && [ "$(kg_keysig "$tmp")" != "$(kg_keysig "$GOOD")" ]; } \
       || { [ "$rotated" = 0 ] && [ "$(kg_keysig "$tmp")" != "$(kg_keysig "$INI")" ]; }; then
        rm -f "$tmp"
        say ERROR "the rewritten config did not pass the checks: left unchanged"
        return 1
    fi
    if mv "$tmp" "$INI"; then
        sync
        if [ "$rotated" = 1 ]; then say WARNING "saved stream key restored, SyncTime now $newst"
        else say INFO "SyncTime now $newst"; fi
    else
        rm -f "$tmp"
        say ERROR "could not write $INI"
        return 1
    fi
    return 0
}

kg_snapshot() {
    [ -f "$INI" ] || { say ERROR "$INI not found"; return 1; }
    cp -p "$INI" "$GOOD.new" && chmod 600 "$GOOD.new" && mv "$GOOD.new" "$GOOD" && sync || { say ERROR "could not write $GOOD"; return 1; }
    say INFO "saved the current key state as $GOOD (SyncTime $(kg_get "$INI" SyncTime))"
}

kg_status() {
    now=$(now_s)
    printf 'now=%s\n' "$now"
    printf 'synctime=%s\n' "$(kg_get "$INI" SyncTime)"
    printf 'syncinterval=%s\n' "$(kg_get "$INI" SyncInterval)"
    if [ -f "$GOOD" ]; then
        printf 'saved=yes\n'
        if [ "$(kg_keysig "$INI")" = "$(kg_keysig "$GOOD")" ]; then printf 'match=yes\n'; else printf 'match=no\n'; fi
    else
        printf 'saved=no\nmatch=unknown\n'
    fi
    if [ -e "$D/disable-keyguard" ]; then printf 'disabled=yes\n'; else printf 'disabled=no\n'; fi
    printf 'ini_mtime=%s\n' "$(ls -l "$INI" 2>/dev/null | tr -s ' ' | cut -d' ' -f6-8)"
}

case "$1" in
apply)    kg_apply ;;
snapshot) kg_snapshot ;;
status)   kg_status ;;
*) sed -n 2,23p "$0"; exit 2 ;;
esac
