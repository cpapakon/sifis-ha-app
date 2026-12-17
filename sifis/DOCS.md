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

The token and key are stored only in this app's configuration on your Home Assistant.

## What Sifis can do

- Read any entity's state, attributes and recent history, and summarise the house
  (who is home, what is open or unlocked, active leak/smoke/gas alarms).
- Run at once: lights, fans, media players, scenes, blinds and shades, and the
  thermostat within comfort limits.
- Ask first, with a Confirm button only you can press: locks, the alarm, valves,
  switches, and garage doors, gates and doors.
- Refuse everything else, including scripts and automations.
- Remember facts and preferences you tell it (`/data/memory.json`).

These rules are enforced in code (`app/tools.py`), not by the AI.

## Commands

- `/new` starts a fresh conversation. Conversations also reset after 30 quiet minutes.

## Logs

The app log shows each request's token use and each tool call. It never logs the
token or the API key.
