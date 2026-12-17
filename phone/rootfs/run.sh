#!/bin/sh
set -e
PW="$(jq -r '.phone_password // ""' /data/options.json)"
if ! printf '%s' "$PW" | grep -Eq '^[A-Za-z0-9]{16,}$'; then
    echo "[phone] Set a phone password in the Configuration tab: letters and digits only, at least 16 characters. Then restart."
    exit 1
fi
mkdir -p /data/astdb
cp /etc/asterisk/pjsip.base.conf /etc/asterisk/pjsip.conf
printf '\n[chris-auth]\ntype = auth\nauth_type = userpass\nusername = chris\npassword = %s\n' "$PW" >> /etc/asterisk/pjsip.conf
chmod 600 /etc/asterisk/pjsip.conf
unset PW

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
