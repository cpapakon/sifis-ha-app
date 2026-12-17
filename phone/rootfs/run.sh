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
cp /etc/asterisk/pjsip.base.conf /etc/asterisk/pjsip.conf
printf '\n[chris-auth]\ntype = auth\nauth_type = userpass\nusername = chris\npassword = %s\n' "$PW_CONF" >> /etc/asterisk/pjsip.conf
chmod 600 /etc/asterisk/pjsip.conf
unset PW PW_CONF

asterisk -f &
AST=$!

# Commands from Home Assistant (the app's stdin). Only "ring" is understood:
# it rings Chris's phone with a short test message.
(
  while read -r line; do
    case "$line" in
      *ring*)
        echo "[phone] ringing chris (test)"
        asterisk -rx "channel originate PJSIP/chris extension s@sifis-test" || true ;;
      *) echo "[phone] ignored stdin command" ;;
    esac
  done
) &

wait "$AST"
