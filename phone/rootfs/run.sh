#!/bin/sh
set -e
opt() { jq -r --arg k "$1" '.[$k] // "" | tostring' /data/options.json; }
mkdir -p /data/astdb /run/sifis
chmod 700 /run/sifis

# Asterisk treats ';' as the start of a comment, so escape it.
conf_escape() { printf '%s' "$1" | sed 's/;/\\;/g'; }
has_space() { case "$1" in *[[:space:]]*) return 0 ;; esac; return 1; }

# --- what is set up ------------------------------------------------------------
PW="$(opt phone_password)"
V_SERVER="$(opt voipms_server | tr -d '[:space:]')"
V_USER="$(opt voipms_username | tr -d '[:space:]')"
V_PASS="$(opt voipms_password)"
MOBILE="$(opt mobile_number | tr -cd '0-9')"
PIN="$(opt call_pin | tr -d '[:space:]')"

VOIP=no
if [ -n "$V_USER" ] || [ -n "$V_PASS" ]; then
  [ -n "$V_SERVER" ] || V_SERVER=toronto1.voip.ms
  case "$V_SERVER" in *[!A-Za-z0-9.-]*) echo "[phone] VoIP.ms server name looks wrong: $V_SERVER"; exit 1 ;; esac
  case "$V_USER" in ""|*[!A-Za-z0-9_]*) echo "[phone] VoIP.ms username looks wrong (it's like 123456_name)."; exit 1 ;; esac
  [ -n "$V_PASS" ] || { echo "[phone] VoIP.ms password is empty. Set it in the Configuration tab."; exit 1; }
  if has_space "$V_PASS"; then echo "[phone] VoIP.ms password contains a space."; exit 1; fi
  VOIP=yes
fi
case "${#MOBILE}" in
  0) ;;
  10) MOBILE="1$MOBILE" ;;
  11) case "$MOBILE" in 1*) ;; *) echo "[phone] Mobile number should be a US/Canada number (10 digits)."; exit 1 ;; esac ;;
  *) echo "[phone] Mobile number should be a US/Canada number (10 digits)."; exit 1 ;;
esac
rm -f /run/sifis/pin
if [ "$VOIP" = yes ]; then
  case "$PIN" in
    [0-9][0-9][0-9][0-9][0-9][0-9]) printf '%s' "$PIN" > /run/sifis/pin; chmod 600 /run/sifis/pin ;;
    "") echo "[phone] No call PIN set: calls to the VoIP.ms number will be refused. Set a 6-digit PIN to allow them." ;;
    *) echo "[phone] Call PIN must be exactly 6 digits: calls to the VoIP.ms number will be refused until it is." ;;
  esac
fi
unset PIN

if [ -n "$PW" ]; then
  [ "${#PW}" -ge 12 ] || { echo "[phone] Phone password is only ${#PW} characters long (12+ needed)."; exit 1; }
  if has_space "$PW"; then echo "[phone] Phone password contains a space."; exit 1; fi
elif [ "$VOIP" = no ]; then
  echo "[phone] Nothing is set up. Set the VoIP.ms details (or a Phone password for Tailscale) in the Configuration tab."
  exit 1
fi

# --- Tailscale (only if the Tailscale phone account is set up) -----------------
TSIP=""
if [ -n "$PW" ]; then
  # Without VoIP.ms, Tailscale is the only way in, so wait for it longer.
  tries=120; [ "$VOIP" = yes ] && tries=15
  for i in $(seq $tries); do
    TSIP="$(ip -4 -o addr show dev tailscale0 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -1)"
    [ -n "$TSIP" ] && break
    [ "$i" = 1 ] && echo "[phone] waiting for Tailscale (is the Tailscale app running?)"
    sleep 2
  done
  if [ -n "$TSIP" ]; then
    echo "[phone] Tailscale phone account on $TSIP"
  elif [ "$VOIP" = no ]; then
    echo "[phone] No Tailscale address found. Start the Tailscale app, then this one."; exit 1
  else
    echo "[phone] Tailscale not found: the SIP app account is off; the VoIP.ms line still works."
  fi
fi

# --- this home's public address (for VoIP.ms audio) ----------------------------
public_ip() {
  for u in https://api.ipify.org https://ipv4.icanhazip.com; do
    ip="$(curl -s -4 -m 8 "$u" 2>/dev/null | tr -d '[:space:]')"
    case "$ip" in *[!0-9.]*|"") ;; *) printf '%s' "$ip"; return 0 ;; esac
  done
  return 1
}

# write_pjsip: build pjsip.conf. Reads the passwords from the options file itself.
write_pjsip() {
  conf=/etc/asterisk/pjsip.conf
  cp /etc/asterisk/pjsip.base.conf "$conf.new"
  chmod 600 "$conf.new"
  {
    echo
    echo "; Who may talk to this phone system: Tailscale phones and the VoIP.ms server."
    echo "[allowed_sources]"
    echo "type = acl"
    echo "deny = 0.0.0.0/0.0.0.0"
    echo "permit = 127.0.0.1"
    if [ -n "$TSIP" ]; then echo "permit = 100.64.0.0/255.192.0.0"; fi
    for a in $VOIP_ADDRS; do echo "permit = $a"; done
  } >> "$conf.new"
  if [ -n "$TSIP" ]; then
    for proto in udp tcp; do
      cat >> "$conf.new" <<EOT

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
    sed "s/@TSIP@/$TSIP/g" /etc/asterisk/pjsip.chris.conf >> "$conf.new"
    PWX="$(conf_escape "$(opt phone_password)")" awk 'BEGIN { printf "\n[chris-auth]\ntype = auth\nauth_type = userpass\nusername = chris\npassword = %s\n", ENVIRON["PWX"] }' >> "$conf.new"
  fi
  if [ "$VOIP" = yes ]; then
    {
      echo
      echo "[transport-voipms]"
      echo "type = transport"
      echo "protocol = udp"
      echo "bind = 0.0.0.0:5080"
      echo "allow_reload = yes"
      if [ -n "$PUBIP" ]; then
        echo "external_signaling_address = $PUBIP"
        echo "external_media_address = $PUBIP"
      fi
      for n in 127.0.0.0/8 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 100.64.0.0/10; do echo "local_net = $n"; done
    } >> "$conf.new"
    # The password goes in through the environment, never on a command line.
    sed -e "s/@USER@/$V_USER/g" -e "s/@SERVER@/$V_SERVER/g" /etc/asterisk/pjsip.voipms.conf \
      | PWX="$(conf_escape "$(opt voipms_password)")" awk '{ if ($0 == "password = @PASS@") print "password = " ENVIRON["PWX"]; else print }' >> "$conf.new"
  fi
  mv "$conf.new" "$conf"
}

PUBIP=""; VOIP_ADDRS=""
if [ "$VOIP" = yes ]; then
  for i in $(seq 30); do
    VOIP_ADDRS="$(getent ahostsv4 "$V_SERVER" 2>/dev/null | awk '$1 ~ /^[0-9.]+$/ {print $1}' | sort -u | tr '\n' ' ')"
    [ -n "$VOIP_ADDRS" ] && break
    [ "$i" = 1 ] && echo "[phone] waiting to look up $V_SERVER"
    sleep 2
  done
  [ -n "$VOIP_ADDRS" ] || { echo "[phone] Couldn't look up $V_SERVER. Check the server name and the internet connection."; exit 1; }
  PUBIP="$(public_ip || true)"
  if [ -n "$PUBIP" ]; then
    echo "[phone] VoIP.ms line: $V_USER at $V_SERVER; this home's public address is $PUBIP"
  else
    echo "[phone] VoIP.ms line: $V_USER at $V_SERVER (public address unknown; audio may be one-way)"
  fi
fi
write_pjsip
unset PW V_PASS

# Who alert and test calls ring: the mobile through VoIP.ms if both are set up,
# otherwise the SIP app over Tailscale.
if [ "$VOIP" = yes ] && [ -n "$MOBILE" ]; then
  TARGET="PJSIP/$MOBILE@voipms"; CONFIRM=1
  echo "[phone] alert calls ring your mobile (ending ${MOBILE#???????}) through VoIP.ms; you press 1 to take one"
elif [ -n "$TSIP" ]; then
  TARGET="PJSIP/chris"; CONFIRM=0
  echo "[phone] alert calls ring the SIP app over Tailscale"
else
  TARGET=""; CONFIRM=0
  echo "[phone] alert calls are OFF: set a mobile number (or the Tailscale phone account)"
fi
printf '[globals]\nALERT_TARGET = %s\nALERT_CONFIRM = %s\n' "$TARGET" "$CONFIRM" > /etc/asterisk/extensions_globals.conf

export SIFIS_HOST="$(opt sifis_host)"
[ -n "$SIFIS_HOST" ] || SIFIS_HOST=14dfab80-sifis
asterisk -f &
AST=$!

ready() {
  for i in $(seq 60); do
    asterisk -rx "pjsip show transports" 2>/dev/null | grep -q "transport-" && return 0
    sleep 1
  done
  return 1
}

( ready; echo "[phone] listening on:"; netstat -lnu 2>/dev/null | grep -E ':(5060|5080) ' || true ) &

if [ "$(opt debug_sip)" = "true" ]; then
  ( ready; asterisk -rx "pjsip set logger on"
    echo "[phone] SIP message logging is ON (turn off debug_sip when done)" ) &
fi

if [ "$VOIP" = yes ]; then
  # Report the VoIP.ms sign-in once it settles, and follow the public address if it changes.
  ( ready || true
    sleep 15
    if asterisk -rx "pjsip show registrations" | grep -q "Registered"; then
      echo "[phone] signed in to VoIP.ms"
    else
      echo "[phone] NOT signed in to VoIP.ms yet: check the username and password"
      asterisk -rx "pjsip show registrations" | grep -E "voipms" || true
    fi
    while sleep 600; do
      ip="$(public_ip || true)"
      if [ -n "$ip" ] && [ "$ip" != "$PUBIP" ]; then
        echo "[phone] public address changed ($PUBIP -> $ip); updating the VoIP.ms line"
        PUBIP="$ip"
        write_pjsip
        asterisk -rx "module reload res_pjsip.so" >/dev/null || true
      fi
    done ) &
fi

# Commands from Home Assistant (the app's stdin, one JSON value per line):
#   "ring"                         test call: rings Chris, plays a short message
#   {"cmd": "alert", "seconds": N} alert call: rings Chris N s (10-60), hands it to Sifis
#   {"cmd": "pin_reset"}           re-open the line after a wrong-PIN lockout
# (A background job's stdin is /dev/null unless redirected explicitly, so keep
# the real stdin on fd 3 and read from that.)
exec 3<&0
(
  while read -r line; do
    cmd="$(printf '%s' "$line" | jq -r 'if type == "object" then (.cmd // "") else . end' 2>/dev/null)"
    case "$cmd" in
      ring)
        if [ -z "$TARGET" ]; then
          echo "[phone] test call: no phone to ring is set up"
        else
          echo "[phone] ringing chris (test)"
          asterisk -rx "channel originate Local/s@ring-chris extension s@sifis-test" || true
        fi ;;
      alert)
        secs="$(printf '%s' "$line" | jq -r '(.seconds // 30) | floor | if . < 10 then 10 elif . > 60 then 60 else . end' 2>/dev/null)"
        if [ -z "$TARGET" ]; then
          echo "[phone] alert call skipped: no phone to ring is set up"
          /usr/local/bin/ha-event sifis_call_failed CHANUNAVAIL
        elif asterisk -rx "core show channels concise" | grep -q "^PJSIP/"; then
          # Already on a call (maybe the last alert): don't ring over it; the loud alert goes out.
          echo "[phone] alert call skipped: a call is already in progress"
          /usr/local/bin/ha-event sifis_call_failed BUSY
        else
          echo "[phone] alert call to chris (${secs:-30} s)"
          /usr/local/bin/ha-event sifis_call_ringing RINGING &
          asterisk -rx "channel originate Local/${secs:-30}@ring-alert extension s@sifis-alert" || true
        fi ;;
      pin_reset)
        rm -f /data/pin_locked /data/pin_fails
        echo "[phone] wrong-PIN lock cleared: calls to the number are allowed again" ;;
      *) echo "[phone] ignored stdin command" ;;
    esac
  done
) <&3 &

wait "$AST"
