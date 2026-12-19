# Sifis

## Setup

| Option | What to enter |
|---|---|
| Telegram bot token | The token from @BotFather |
| Claude API key | An API key from platform.claude.com |
| Your Telegram user ID | Leave 0 at first; message the bot and it tells you your ID |
| Home name | What Sifis calls the house |
| Claude model | `claude-opus-5-5` |
| Effort | `low` is fastest and cheapest; raise it if answers feel shallow |
| Spoken replies | On: a voice note gets a spoken reply as well as text |
| Speech-to-text entity | `stt.home_assistant_cloud` (any HA `stt.*` entity) |
| Text-to-speech entity | `tts.home_assistant_cloud` (any HA `tts.*` entity) |
| Your language | `en-US` (what you speak) |
| Sifis's voice language | `el-GR`: English with a Greek accent, like the kitchen display |
| Sifis's voice | `NestorasNeural` |

The token and key are stored only in this app's configuration on your Home Assistant.

## What Sifis can do

- Read any entity's state, attributes and recent history, and summarise the house
  (who is home, what is open or unlocked, active leak/smoke/gas alarms).
- Run at once: lights, fans, media players, scenes, blinds and shades, and the
  thermostat within comfort limits.
- Open or close the west and east garage doors at once, with no confirmation. The
  openers toggle, so Sifis reads the door sensor first, presses only if the door
  isn't already where you asked, and tells you in Telegram if it didn't move.
- Ask first, with a Telegram Confirm button only you can press: locks, the alarm,
  valves, switches, scripts, buttons, automations, gate or door covers, and any
  other action on an entity that isn't in the run-at-once list.
- Refuse system actions: updates, and anything that deletes, removes, reloads,
  restarts, reboots, installs or resets.
- Listen to voice notes: Home Assistant's speech-to-text transcribes them, Sifis
  shows the transcript with its answer, and speaks the answer back as a voice note.
- Answer the phone: with the Sifis Phone app installed, dial 100 and talk to Sifis.
  Same rules and the same conversation as Telegram; confirmations still arrive in Telegram.
- Remember facts and preferences you tell it (`/data/memory.json`).

These rules are enforced in code (`app/tools.py`), not by the AI.

## Commands

- `/new` starts a fresh conversation. Conversations also reset after 30 quiet minutes.

## Logs

The app log shows each request's token use and each tool call. It never logs the
token or the API key.

## Alert calls

When a Home Assistant alert script sends Sifis an alert on its stdin
(`hassio.app_stdin` with `{"cmd": "alert", "title", "message", "ack", "tag"}`),
Sifis posts it to Telegram and waits for the Sifis Phone app to ring you.
If you pick up (within 2 minutes), Sifis reads the alert out, fires
`sifis_alert_answered` (with the tag) and sends the alert's "I'm on it" action
(`mobile_app_notification_action` with the `ack` id), then keeps talking with you.

## Phone line notices

Home Assistant can send Sifis a message for you on Telegram through the app's
stdin: `{"cmd": "notify", "text": "...", "unlock_button": true}`. The Sifis Phone
app uses this for wrong PINs; `unlock_button` adds a **Re-enable calls** button
that clears a wrong-PIN lock on the phone line.

Sifis also records the "press 1" prompt for alert calls in its own voice
(`/share/sifis/alert-prompt.wav`) when it starts.

## Speech check

To hear how Sifis sounds on a call, send the app's stdin
`{"cmd": "speechcheck", "texts": ["Press one to hear the alert."], "send": true}`.
Sifis speaks each text at phone quality, transcribes it back with speech-to-text,
and logs what he meant next to what was heard. With `send`, he also posts both and
the audio to Telegram. Add `"engine"` (a TTS entity such as an ElevenLabs one), `"voice"` and `"language"` to
try another
voice without changing the settings. After every call he keeps a recording of his own side of it
(not yours) in `/share/sifis/last-call.wav` and logs the same check for each thing he said.

## Daily house status

Home Assistant's 7:30 "Daily Home Status" automation writes one line to this
app's stdin:

    {"cmd": "daily_status", "summary": "All clear", "report": "..."}

Sifis saves it to `/share/sifis/daily-status.json` and publishes it as
`sensor.orangewood_daily_status`: the state is the short summary, and the
`report` attribute holds the full text (`generated` is when, in UTC). A sensor
set this way is lost when Home Assistant restarts, so Sifis checks every five
minutes and puts it back from the saved file. The morning brief reads it.
