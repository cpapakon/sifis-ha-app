# Sifis

A personal home assistant for Home Assistant. Chat with your house on Telegram;
Sifis answers from live Home Assistant data using Claude.

## Install

1. In Home Assistant: **Settings → Apps → App store → ⋮ → Repositories**, add
   `https://github.com/cpapakon/sifis-ha-app`.
2. Install **Sifis**, open its **Configuration** tab and fill in the Telegram bot
   token and the Claude API key. Save and start the app.
3. Message your bot. It replies with your Telegram user ID; put that in
   **Your Telegram user ID**, save and restart. Sifis now answers only you.

See [sifis/DOCS.md](sifis/DOCS.md) for what Sifis can and cannot do.

## Apps in this repository

- **Sifis**: the Telegram assistant.
- **Sifis Phone**: a small phone system (Asterisk), reachable only over Tailscale, so you can call Sifis.
