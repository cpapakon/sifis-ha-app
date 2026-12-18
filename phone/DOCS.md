# Sifis Phone

A small phone system (Asterisk) on your Home Assistant box, so you can call
Sifis, and Sifis can call you. It works two ways; you can use either or both:

- **A VoIP.ms phone number** (recommended): call the number from any phone, type
  your PIN, and you're talking to Sifis. Alert calls ring your mobile.
- **Tailscale**: a SIP app (like Linphone) on your phone signs in over Tailscale.

## VoIP.ms setup

1. In the VoIP.ms portal: a sub-account (User/Password authentication, device
   type "Asterisk, IP PBX, Gateway or VoIP Switch", international calls off),
   and a number (DID) routed to it (SIP/IAX → the sub-account).
2. In this app's Configuration tab:
   - **VoIP.ms server**: the sub-account's server, e.g. `toronto1.voip.ms`
   - **VoIP.ms sub-account username** and **password**
   - **Your mobile number**: alert calls ring it (10 digits)
   - **Call-in PIN**: 6 digits
3. Start the app. The log says `signed in to VoIP.ms` when the line is up.
4. Turn off "SIP ALG" on your router if it has that setting (it breaks call audio).

No router ports need opening: the house signs in to VoIP.ms and keeps that
connection open, and calls come back along it. If calls have one-way audio, your
router may need UDP 10000–10099 forwarded to Home Assistant.

## Calling in

Call the number. You hear "please enter your password": type the 6-digit PIN.
- 3 tries per call.
- Every wrong PIN is reported (event `sifis_pin_failed`; the Sifis automation
  sends it to Telegram).
- 5 wrong in an hour lock the line: callers hear "not in service" until you tap
  **Re-enable calls** in Telegram (or send `{"cmd": "pin_reset"}` to this app's stdin).
  Restarting the app does not clear the lock.

## Alert calls

`hassio.app_stdin` with `{"cmd": "alert", "seconds": 30}` rings you for that many
seconds (10 to 60): your mobile through VoIP.ms if set up, else the Tailscale SIP app.

On the mobile, Sifis asks you to **press 1**. That way a voicemail that picks up
never counts as you answering. Press 1 and Sifis reads out the alert. Calls from
Sifis to you never ask for the PIN.

Events, so an alert script never waits on a dead line:
- `sifis_call_ringing`: your phone is being rung.
- `sifis_call_failed` (`status`: NOANSWER, BUSY, CHANUNAVAIL, NOCONFIRM, ...): no
  answer, a voicemail picked up (NOCONFIRM), or a call was already in progress.
  Send the loud alert now.

`"ring"` on stdin makes a short test call.

## Tailscale setup (optional)

1. Install the Tailscale app on Home Assistant and on your phone, same account.
2. Set **Tailscale phone password** (12+ characters, no spaces).
3. In your phone's SIP app add an account: username `chris`, the password, server
   = Home Assistant's Tailscale address, transport TCP. Call `100` for Sifis, `101`
   for an echo test.

Leave the password empty to turn this off.

## Safety

- Only Tailscale addresses and the VoIP.ms server may talk to this phone system.
  Do not forward port 5060 or 5080 on your router.
- In VoIP.ms keep international calls off and the call limits low.

## Ports

VoIP.ms line: SIP on UDP 5080. Tailscale: SIP on 5060 (UDP and TCP). Audio: UDP 10000–10099.
