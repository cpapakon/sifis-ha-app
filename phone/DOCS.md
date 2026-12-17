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
4. Call `100`. For now you hear a greeting and an echo test; Sifis himself takes
   over that number in the next version.

## Ports

SIP on 5060 (UDP and TCP), audio on UDP 10000–10099. SIP tells phones to use the
Tailscale address, so start the Tailscale app first; this app waits up to 4 minutes for it.
