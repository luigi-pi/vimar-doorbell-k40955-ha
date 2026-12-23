#!/bin/sh
# Test home-assistant/mosquitto-accesscontrollist.example against a throw-away Mosquitto on 127.0.0.1:18883.
# Needs mosquitto, mosquitto_pub, mosquitto_sub, mosquitto_passwd (Debian/Ubuntu: apt install mosquitto mosquitto-clients).
# The add-on logs people in with Home Assistant users instead of a password file, but it uses Mosquitto's own
# acl_file, so what is tested here (who may read and write which topic) is what the add-on does.
#
#     sh tests/test_broker_acl.sh
set -u
cd "$(dirname "$0")/.."
for t in mosquitto mosquitto_pub mosquitto_sub mosquitto_passwd; do
    command -v $t >/dev/null 2>&1 || { echo "SKIP: $t not installed"; exit 0; }
done
T=$(mktemp -d)
PORT=18883
fails=0; checks=0
cleanup() { [ -n "${PID:-}" ] && kill "$PID" 2>/dev/null; rm -rf "$T"; }
trap cleanup EXIT

mosquitto_passwd -b -c "$T/pw" homeassistant ha-secret >/dev/null 2>&1
mosquitto_passwd -b "$T/pw" addons ad-secret >/dev/null 2>&1
mosquitto_passwd -b "$T/pw" vimar vimar-secret >/dev/null 2>&1
mosquitto_passwd -b "$T/pw" stranger st-secret >/dev/null 2>&1       # a user without a block
cp home-assistant/mosquitto-accesscontrollist.example "$T/acl"
cat > "$T/m.conf" <<CONF
user root
listener $PORT 127.0.0.1
allow_anonymous false
password_file $T/pw
acl_file $T/acl
persistence false
CONF
mosquitto -c "$T/m.conf" >"$T/broker.log" 2>&1 &
PID=$!
sleep 1
kill -0 "$PID" 2>/dev/null || { echo "broker did not start:"; cat "$T/broker.log"; exit 1; }

# pub USER PASSWORD TOPIC [-r] [PAYLOAD] -> "ok" if the broker took the message, "denied" if it answered "Not authorized".
# (MQTT 5 is used for this test only because it makes the broker say so; the bridge speaks 3.1.1, where a refused
# publish is dropped without a word. The decision is the same.)
pub() { mosquitto_pub -V mqttv5 -h 127.0.0.1 -p $PORT -u "$1" -P "$2" -t "$3" -m "${5:-PRESS}" -q 1 ${4:-} >"$T/out" 2>&1
        if grep -qi "not authorized" "$T/out"; then echo denied; else echo ok; fi; }
# reads USER PASSWORD FILTER TOPIC -> "ok" if a message that is stored on TOPIC reaches a client that subscribed to FILTER.
# (Mosquitto's ACL file does not refuse the SUBSCRIBE itself, it stops the delivery. So test what arrives.)
reads() { mosquitto_sub -V mqttv5 -h 127.0.0.1 -p $PORT -u "$1" -P "$2" -t "$3" -v -W 2 >"$T/out" 2>&1
          if grep -q "^$4 " "$T/out"; then echo ok; else echo denied; fi; }
expect() { checks=$((checks+1)); if [ "$2" != "$3" ]; then fails=$((fails+1)); echo "FAIL: $1: got $2, want $3"; fi; }

# stored messages that a client could receive (published by Home Assistant, which may write everywhere)
H="homeassistant ha-secret"
for t in vimar/k40955/cmd/open_gate vimar/k40955/state zigbee2mqtt/secret homeassistant/status; do
    [ "$(pub $H $t -r stored)" = ok ] || { echo "setup failed for $t"; exit 1; }
done

V=vimar; VP=vimar-secret
# the monitor may do what the bridge does ...
expect "monitor receives its commands"         "$(reads $V $VP 'vimar/k40955/cmd/+' vimar/k40955/cmd/open_gate)" ok
expect "monitor receives HA status"            "$(reads $V $VP homeassistant/status homeassistant/status)" ok
for t in status state event stats log; do
    expect "monitor publishes vimar/k40955/$t" "$(pub $V $VP vimar/k40955/$t -r online)" ok
done
for k in event sensor button; do
    expect "monitor publishes $k discovery"    "$(pub $V $VP homeassistant/$k/vimar_k40955/call_state/config -r '{}')" ok
done
# ... and nothing else
for t in open_gate reboot answer_remote end_remote video_hq log_level; do
    expect "monitor may NOT publish cmd/$t"    "$(pub $V $VP vimar/k40955/cmd/$t)" denied
done
expect "monitor may NOT read others with #"    "$(reads $V $VP '#' zigbee2mqtt/secret)" denied
expect "monitor may NOT read its own state"    "$(reads $V $VP '#' vimar/k40955/state)" denied
expect "monitor may NOT write other topics"    "$(pub $V $VP zigbee2mqtt/bridge/request/permit_join)" denied
expect "monitor may NOT write other discovery" "$(pub $V $VP homeassistant/switch/other_device/x/config -r '{}')" denied
expect "monitor may NOT write homeassistant/status" "$(pub $V $VP homeassistant/status -r online)" denied

# Home Assistant and the add-ons keep full access
expect "homeassistant presses a button"        "$(pub homeassistant ha-secret vimar/k40955/cmd/open_gate)" ok
expect "homeassistant reads everything"        "$(reads homeassistant ha-secret '#' zigbee2mqtt/secret)" ok
expect "addons reads everything"               "$(reads addons ad-secret '#' zigbee2mqtt/secret)" ok
# a login without a block gets nothing
expect "unlisted user may NOT press a button"  "$(pub stranger st-secret vimar/k40955/cmd/open_gate)" denied
expect "unlisted user may NOT read"            "$(reads stranger st-secret '#' zigbee2mqtt/secret)" denied
expect "unlisted user may NOT read commands"   "$(reads stranger st-secret '#' vimar/k40955/cmd/open_gate)" denied

echo "$checks checks, $fails failures"
[ "$fails" = 0 ]
