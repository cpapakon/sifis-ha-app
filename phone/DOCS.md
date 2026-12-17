# Sifis Phone

A small phone system (Asterisk) on your Home Assistant box. Your phone's SIP app
signs in to it over Tailscale, so you can call Sifis, and Sifis can call you.

## Safety

- It only talks to Tailscale addresses (100.64.0.0/10). Anything from your home
  network or the internet is refused. Do not forward its ports on your router.
- Your phone signs in as `chris` with the password you set here.

## Setup

1. Install the Tailscale app on Home Assistant and on your phone, same account.
2. Set **Phone password** (12+ characters, no spaces) and start this app.
3. In your phone's SIP app (Linphone is a good free choice), add an account:
   - Username: `chris`
   - Password: the phone password
   - Domain / server: your Home Assistant's Tailscale address (e.g. `100.x.y.z`)
   - Transport: TCP
4. Call `100` to talk to Sifis (the Sifis app must be running).
   Call `101` for an echo test of the line itself.

## Ports

SIP on 5060 (UDP and TCP), audio on UDP 10000–10099. SIP tells phones to use the
Tailscale address, so start the Tailscale app first; this app waits up to 4 minutes for it.

## Alert calls

`hassio.app_stdin` with `{"cmd": "alert", "seconds": 30}` rings your phone as
"Sifis (100)" for that many seconds (10 to 60). The app fires Home Assistant
events so an alert script never waits on a dead line:

- `sifis_call_ringing`: the phone is being rung.
- `sifis_call_failed` (`status`: NOANSWER, BUSY, CHANUNAVAIL, ...): no answer, or
  you were already on a call. Send the loud alert now.

If you answer, the call goes to Sifis, which reads out the alert.
