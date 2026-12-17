#!/bin/sh
set -e
PW="$(jq -r '.phone_password // ""' /data/options.json)"
fail() {
    echo "[phone] Phone password problem: $1"
    echo "[phone] Fix it in the Configuration tab (12+ characters, no spaces), press Save, then start the app."
    exit 1
}
[ -n "$PW" ] || fail "it is empty (was the Configuration saved?)"
[ "${#PW}" -ge 12 ] || fail "it is only ${#PW} characters long"
case "$PW" in *[[:space:]]*) fail "it contains a space" ;; esac
# Asterisk treats ';' as the start of a comment, so escape it.
PW_CONF="$(printf '%s' "$PW" | sed 's/;/\\;/g')"
mkdir -p /data/astdb

# Wait for this box's Tailscale address; the phone can only reach us there.
TSIP=""
for i in $(seq 120); do
    TSIP="$(ip -4 -o addr show dev tailscale0 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -1)"
    [ -n "$TSIP" ] && break
    [ "$i" = 1 ] && echo "[phone] waiting for Tailscale (is the Tailscale app running?)"
    sleep 2
done
[ -n "$TSIP" ] || { echo "[phone] No Tailscale address found. Start the Tailscale app, then this one."; exit 1; }
echo "[phone] using Tailscale address $TSIP"

sed "s/@TSIP@/$TSIP/g" /etc/asterisk/pjsip.base.conf > /etc/asterisk/pjsip.conf
for proto in udp tcp; do
  cat >> /etc/asterisk/pjsip.conf <<EOT

[transport-$proto]
type = transport
protocol = $proto
bind = 0.0.0.0:5060
; Tell phones to use the Tailscale address, never the home-network one.
external_signaling_address = $TSIP
external_media_address = $TSIP
local_net = 127.0.0.0/8
EOT
done
printf '\n[chris-auth]\ntype = auth\nauth_type = userpass\nusername = chris\npassword = %s\n' "$PW_CONF" >> /etc/asterisk/pjsip.conf
chmod 600 /etc/asterisk/pjsip.conf
unset PW PW_CONF

export SIFIS_HOST="$(jq -r '.sifis_host // "14dfab80-sifis"' /data/options.json)"
asterisk -f &
AST=$!

( for i in $(seq 60); do
    asterisk -rx "pjsip show transports" 2>/dev/null | grep -q transport-udp && break
    sleep 1
  done
  echo "[phone] listening on:"; netstat -lnut 2>/dev/null | grep ':5060 ' ) &

if [ "$(jq -r '.debug_sip // false' /data/options.json)" = "true" ]; then
  ( for i in $(seq 60); do
      asterisk -rx "pjsip show transports" 2>/dev/null | grep -q transport-udp && break
      sleep 1
    done
    asterisk -rx "pjsip set logger on"
    echo "[phone] SIP message logging is ON (turn off debug_sip when done)" ) &
fi

# Commands from Home Assistant (the app's stdin, one JSON value per line):
#   "ring"                         test call: rings Chris, plays a short message
#   {"cmd": "alert", "seconds": N} alert call: rings Chris N s (10-60), hands it to Sifis
# (A background job's stdin is /dev/null unless redirected explicitly, so keep
# the real stdin on fd 3 and read from that.)
exec 3<&0
(
  while read -r line; do
    cmd="$(printf '%s' "$line" | jq -r 'if type == "object" then (.cmd // "") else . end' 2>/dev/null)"
    case "$cmd" in
      ring)
        echo "[phone] ringing chris (test)"
        asterisk -rx "channel originate Local/s@ring-chris extension s@sifis-test" || true ;;
      alert)
        secs="$(printf '%s' "$line" | jq -r '(.seconds // 30) | floor | if . < 10 then 10 elif . > 60 then 60 else . end' 2>/dev/null)"
        if asterisk -rx "core show channels concise" | grep -q "^PJSIP/chris-"; then
          # Already on a call (maybe the last alert): don't ring over it; the loud alert goes out.
          echo "[phone] alert call skipped: chris is already on a call"
          /usr/local/bin/ha-event sifis_call_failed BUSY
        else
          echo "[phone] alert call to chris (${secs:-30} s)"
          /usr/local/bin/ha-event sifis_call_ringing RINGING &
          asterisk -rx "channel originate Local/${secs:-30}@ring-alert extension s@sifis-alert" || true
        fi ;;
      *) echo "[phone] ignored stdin command" ;;
    esac
  done
) <&3 &

wait "$AST"
