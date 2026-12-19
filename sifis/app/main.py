"""Sifis: a Telegram chat front end for Home Assistant, powered by Claude."""

import json
import os
import secrets
import sys
import threading
import time
import wave

from brain import Brain
from call import CallServer
from ha import HomeAssistant
from memory import Memory
from telegram import Telegram
from tools import Toolbox
import voice

OPTIONS_PATH = os.environ.get("SIFIS_OPTIONS", "/data/options.json")
CONFIRM_TTL = 5 * 60
MAX_VOICE_SECONDS = 5 * 60
MAX_SPOKEN_CHARS = 1500
ALERT_FRESH_SEC = 120
ACK_REFIRE = (3, 10)  # seconds after answering
PHONE_APP = os.environ.get("SIFIS_PHONE_APP", "14dfab80_sifis_phone")
SHARE_DIR = os.environ.get("SIFIS_SHARE_DIR", "/share/sifis")
DAILY_STATUS_FILE = os.path.join(SHARE_DIR, "daily-status.json")
DAILY_STATUS_ENTITY = "sensor.orangewood_daily_status"
# Short sentences (each full stop is a pause) and "one" spelled out: the Greek
# voice read "1" in Greek, which made the prompt hard to understand.
ALERT_PROMPT = "Sifis here. ... There is an alert from home. ... Press one to hear the alert."
ALERT_PROMPT_TEMPO = 1.0  # below 1 slows it down; 0.85 was too slow
LEAD_SILENCE = b"\0" * (2 * 8000 * 7 // 10)  # 0.7 s: a phone line just answered can clip the first syllable


def log(msg):
    print(f"[sifis] {msg}", flush=True)


def load_options():
    with open(OPTIONS_PATH) as f:
        opts = json.load(f)
    missing = [k for k in ("telegram_bot_token", "anthropic_api_key") if not opts.get(k)]
    if missing:
        log(f"Set {', '.join(missing)} in the app's Configuration tab, then restart the app.")
        sys.exit(1)
    return opts


class Sifis:
    def __init__(self, opts):
        self.owner = int(opts.get("allowed_telegram_user_id") or 0)
        self.tg = Telegram(opts["telegram_bot_token"])
        self.ha = HomeAssistant()
        self.memory = Memory()
        self.pending = {}  # confirm id -> action waiting for the owner's tap
        self.chat_id = self.owner or None  # a private chat's id is the user's id
        self.brain_lock = threading.Lock()  # Telegram and phone calls share one conversation
        self.stt_engine = opts.get("stt_engine") or "stt.home_assistant_cloud"
        self.tts_engine = opts.get("tts_engine") or "tts.home_assistant_cloud"
        self.language = opts.get("language") or "en-US"          # what you speak
        self.tts_language = opts.get("tts_language") or self.language  # how Sifis speaks
        self.tts_voice = opts.get("tts_voice") or None
        self.say_name = opts.get("say_name") or None
        self.voice_replies = opts.get("voice_replies", True)
        self.alerts = []  # recent alerts from Home Assistant, waiting for Chris to answer the call
        self.alerts_lock = threading.Lock()
        self.speech_cache = {}  # announcement text -> 8 kHz call audio, made ahead of time
        self.toolbox = Toolbox(self.ha, self.memory, self.request_confirmation, self.notify_owner)
        tz = self.ha.config().get("time_zone", "UTC")
        self.brain = Brain(
            api_key=opts["anthropic_api_key"],
            model=opts.get("model") or "claude-opus-5-5",
            effort=opts.get("effort") or "low",
            home_name=opts.get("home_name") or "the house",
            tz=tz,
            toolbox=self.toolbox,
            memory=self.memory,
        )

    def ask_brain(self, text, voice=False, call=False):
        with self.brain_lock:
            return self.brain.ask(text, voice=voice, call=call)

    # --- confirmations ------------------------------------------------------

    def notify_owner(self, text):
        if not self.chat_id:
            return
        try:
            self.tg.send(self.chat_id, text)
        except Exception as e:
            log(f"couldn't message the owner: {type(e).__name__}")

    def request_confirmation(self, entity_id, service, data, label):
        cid = secrets.token_hex(6)
        self.pending[cid] = {"entity_id": entity_id, "service": service, "data": data,
                             "label": label, "expires": time.time() + CONFIRM_TTL}
        extra = f" {json.dumps(data)}" if data else ""
        words = service.replace("_", " ")
        self.tg.send(self.chat_id, f"Confirm: {words} {label}?{extra}",
                     buttons=[[{"text": "Confirm", "callback_data": f"ok:{cid}"},
                               {"text": "Cancel", "callback_data": f"no:{cid}"}]])

    def on_callback(self, cq):
        user = cq.get("from", {}).get("id")
        msg = cq.get("message") or {}
        if user != self.owner:
            self.tg.answer_callback(cq["id"], "Not allowed.")
            log(f"ignored button press from user {user}")
            return
        verb, _, cid = (cq.get("data") or "").partition(":")
        chat, mid = msg.get("chat", {}).get("id"), msg.get("message_id")
        if verb == "phoneunlock":
            self.reopen_phone_line(cq, chat, mid, msg)
            return
        action = self.pending.pop(cid, None)
        if not action or action["expires"] < time.time():
            self.tg.answer_callback(cq["id"], "Expired")
            self.tg.edit(chat, mid, (msg.get("text") or "") + "\n(expired; ask again)")
            return
        what = f"{action['service'].replace('_', ' ')} {action['label']}"
        if verb != "ok":
            self.tg.answer_callback(cq["id"], "Cancelled")
            self.tg.edit(chat, mid, f"Cancelled: {what}")
            self.brain.add_note(f"The owner cancelled: {what}.")
            return
        try:
            # Re-check the rules at the moment of execution; the tap only approves.
            decision, reason = self.toolbox.check_action(
                action["entity_id"], action["service"], action["data"])
            if decision == "refuse":
                raise RuntimeError(reason)
            result = self.toolbox.execute(action["entity_id"], action["service"], action["data"])
            self.tg.answer_callback(cq["id"], "Done")
            self.tg.edit(chat, mid, f"Done: {what} (now {result['state_now']})")
            self.brain.add_note(f"The owner confirmed and it ran: {what}; state now {result['state_now']}.")
            log(f"confirmed {action['entity_id']} {action['service']}")
        except Exception as e:
            self.tg.answer_callback(cq["id"], "Failed")
            self.tg.edit(chat, mid, f"Failed: {what} ({e})")
            self.brain.add_note(f"The owner confirmed {what}, but it failed: {e}.")

    # --- messages -----------------------------------------------------------

    def on_message(self, m):
        user = m.get("from", {}).get("id")
        chat = m["chat"]["id"]
        if self.owner == 0:
            self.tg.send(chat, f"Sifis isn't set up yet. Your Telegram user ID is {user}. "
                               "Put it in the Sifis app configuration and restart the app.")
            log(f"setup mode: message from Telegram user {user}")
            return
        if user != self.owner or m["chat"].get("type") != "private":
            log(f"ignored message from user {user} in chat {chat}")
            return
        self.chat_id = chat
        audio = m.get("voice") or m.get("audio")
        if audio:
            self.on_voice(chat, audio)
            return
        text = m.get("text")
        if text is None:
            self.tg.send(chat, "I can read text and listen to voice notes, but not that kind of message yet.")
            return
        if text.strip() in ("/start", "/new"):
            with self.brain_lock:
                self.brain.reset()
            self.tg.send(chat, "Fresh start. What do you need?")
            return
        self.tg.typing(chat)
        reply = self.ask_brain(text)
        self.tg.send(chat, reply)

    def on_voice(self, chat, audio):
        if (audio.get("duration") or 0) > MAX_VOICE_SECONDS:
            self.tg.send(chat, "That voice note is too long for me; keep it under 5 minutes.")
            return
        self.tg.typing(chat)
        try:
            pcm = voice.to_pcm16k(self.tg.download(audio["file_id"]))
            text = self.ha.speech_to_text(self.stt_engine, pcm, self.language)
        except Exception as e:
            log(f"speech-to-text failed: {type(e).__name__}: {e}")
            self.tg.send(chat, f"I couldn't make out that voice note ({type(e).__name__}). "
                               "Try again, or type it.")
            return
        if not text:
            self.tg.send(chat, "I didn't catch any words in that voice note.")
            return
        log(f"voice note transcribed ({len(text)} chars)")
        reply = self.ask_brain(text, voice=True)
        self.tg.send(chat, f"🎙 \"{text}\"\n\n{reply}")
        if self.voice_replies:
            self.speak(chat, reply)

    def speak(self, chat, text):
        if len(text) > MAX_SPOKEN_CHARS:
            text = text[:MAX_SPOKEN_CHARS].rsplit(" ", 1)[0] + ". The rest is in the text above."
        self.tg.typing(chat, "record_voice")
        try:
            ogg = voice.to_ogg_opus(self.ha.text_to_speech(self.tts_engine, text, self.tts_language, self.tts_voice, self.say_name))
            self.tg.send_voice(chat, ogg)
        except Exception as e:
            log(f"text-to-speech failed: {type(e).__name__}: {e}")

    # --- alerts (Home Assistant -> stdin -> phone call) -------------------------

    def read_stdin(self):
        """Home Assistant writes one JSON value per line to the app's stdin."""
        for line in sys.stdin:
            try:
                cmd = json.loads(line)
            except ValueError:
                log("ignored a stdin line that isn't JSON")
                continue
            if isinstance(cmd, dict) and cmd.get("cmd") == "alert":
                self.on_alert(cmd)
            elif isinstance(cmd, dict) and cmd.get("cmd") == "notify":
                self.on_notify(cmd)
            elif isinstance(cmd, dict) and cmd.get("cmd") == "daily_status":
                self.on_daily_status(cmd)
            elif isinstance(cmd, dict) and cmd.get("cmd") == "speechcheck":
                threading.Thread(target=self.on_speech_check, args=(cmd,), daemon=True).start()
            else:
                log("ignored a stdin command")

    def on_alert(self, cmd):
        alert = {"title": str(cmd.get("title") or "Alert"), "message": str(cmd.get("message") or ""),
                 "ack": str(cmd.get("ack") or ""), "tag": str(cmd.get("tag") or ""),
                 "time": time.time()}
        with self.alerts_lock:
            self.alerts = [a for a in self.alerts
                           if a["tag"] != alert["tag"] and time.time() - a["time"] < ALERT_FRESH_SEC]
            self.alerts.append(alert)
        log(f"alert received: {alert['tag'] or alert['title']}")
        with self.alerts_lock:
            upcoming = self.alert_speech(self.alerts)
        threading.Thread(target=self.prepare_speech, args=(upcoming,), daemon=True).start()
        if self.chat_id:
            try:
                self.tg.send(self.chat_id, f"🚨 {alert['title']}\n{alert['message']}\n(calling you now)")
            except Exception as e:
                log(f"couldn't post the alert to Telegram: {type(e).__name__}")

    def on_notify(self, cmd):
        """A message from Home Assistant for the owner, e.g. a wrong PIN on the phone line."""
        text = str(cmd.get("text") or "").strip()
        if not text or not self.chat_id:
            return
        buttons = None
        if cmd.get("unlock_button"):
            buttons = [[{"text": "Re-enable calls", "callback_data": "phoneunlock:"}]]
        try:
            self.tg.send(self.chat_id, text, buttons=buttons)
        except Exception as e:
            log(f"couldn't post a notice to Telegram: {type(e).__name__}")

    # --- daily house status, kept in a sensor for the morning brief -------------

    def on_daily_status(self, cmd):
        """Home Assistant's 7:30 house check: save it and publish it as a sensor."""
        status = {"summary": str(cmd.get("summary") or "")[:250],
                  "report": str(cmd.get("report") or ""),
                  "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        try:
            os.makedirs(os.path.dirname(DAILY_STATUS_FILE), exist_ok=True)
            with open(DAILY_STATUS_FILE, "w") as f:
                json.dump(status, f)
        except OSError as e:
            log(f"couldn't save the daily status: {e}")
        self.publish_daily_status(status)
        log(f"daily status: {status['summary']}")

    def publish_daily_status(self, status):
        try:
            self.ha.set_state(DAILY_STATUS_ENTITY, status["summary"] or "unknown", {
                "friendly_name": "Orangewood daily status",
                "icon": "mdi:home-heart",
                "report": status["report"],
                "generated": status["generated"]})
            return True
        except Exception as e:
            log(f"couldn't publish the daily status: {type(e).__name__}")
            return False

    def keep_daily_status(self):
        """A sensor set over the API is lost when Home Assistant restarts: put it back."""
        while True:
            try:
                with open(DAILY_STATUS_FILE) as f:
                    status = json.load(f)
                try:
                    self.ha.state(DAILY_STATUS_ENTITY)
                except Exception:
                    if self.publish_daily_status(status):
                        log("daily status sensor restored")
            except (OSError, ValueError):
                pass
            time.sleep(300)

    # --- speech check: how does Sifis sound on the phone? ------------------------

    def hear_back(self, text, pcm8k, tag=""):
        """Transcribe phone-quality audio of Sifis and log it next to what he meant to say."""
        try:
            heard = self.ha.speech_to_text(self.stt_engine, voice.pcm8k_to_pcm16k(pcm8k), self.language)
        except Exception as e:
            heard = f"(speech-to-text failed: {type(e).__name__})"
        log(f"speech check{' [' + tag + ']' if tag else ''} | meant: {text!r} | heard: {heard!r}")
        return heard

    def check_call_speech(self, spoken):
        """After a call: keep a recording of Sifis's side and check each thing he said."""
        try:
            os.makedirs(SHARE_DIR, exist_ok=True)
            gap = b"\0" * 8000  # 0.5 s between utterances
            path = os.path.join(SHARE_DIR, "last-call.wav")
            with wave.open(path + ".tmp", "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(8000)
                w.writeframes(gap.join(pcm for _, pcm in spoken))
            os.replace(path + ".tmp", path)
        except Exception as e:
            log(f"couldn't save the call recording: {type(e).__name__}")
        for text, pcm in spoken:
            if len(pcm) > 2 * 8000 // 2:  # skip anything under half a second
                self.hear_back(text, pcm)

    def on_speech_check(self, cmd):
        """stdin {"cmd": "speechcheck", "texts": [...], "send": true}: speak each text as on a call,
        transcribe it back, and (with send) post both plus the audio to Telegram."""
        texts = cmd.get("texts") or ([cmd["text"]] if cmd.get("text") else [ALERT_PROMPT])
        for text in [str(t) for t in texts][:20]:
            try:
                # "voice"/"language" try another voice without changing the settings
                audio = self.ha.text_to_speech(cmd.get("engine") or self.tts_engine, text,
                                               cmd.get("language") or self.tts_language,
                                               cmd.get("voice") or self.tts_voice,
                                               cmd.get("say_name", self.say_name))
                heard = self.hear_back(text, voice.to_pcm8k(audio),
                                       " ".join(str(x) for x in (cmd.get("engine"), cmd.get("label") or cmd.get("voice")) if x))
            except Exception as e:
                log(f"speech check failed: {type(e).__name__}: {e}")
                continue
            if cmd.get("send") and self.chat_id:
                try:
                    who = " ".join(x for x in (cmd.get("engine"), cmd.get("label") or cmd.get("voice")) if x) \
                        or self.tts_voice or "default voice"
                    self.tg.send(self.chat_id, f"🔊 Speech check ({who})\nMeant: {text}\nHeard: {heard}")
                    self.tg.send_voice(self.chat_id, voice.to_ogg_opus(audio))
                except Exception as e:
                    log(f"couldn't post the speech check: {type(e).__name__}")

    def reopen_phone_line(self, cq, chat, mid, msg):
        try:
            self.ha.call_service("hassio", "app_stdin", {"app": PHONE_APP, "input": {"cmd": "pin_reset"}})
        except Exception as e:
            self.tg.answer_callback(cq["id"], "Failed")
            self.tg.send(chat, f"Couldn't re-enable calls ({type(e).__name__}). "
                               "Restarting the Sifis Phone app does not clear the lock; try the button again.")
            log(f"phone unlock failed: {type(e).__name__}: {e}")
            return
        self.tg.answer_callback(cq["id"], "Calls re-enabled")
        self.tg.edit(chat, mid, (msg.get("text") or "") + "\n\n✅ Calls re-enabled.")
        log("phone line re-enabled from Telegram")

    def write_alert_prompt(self):
        """Record the "press 1" prompt in Sifis's voice for the phone app to play on alert calls."""
        path = os.path.join(SHARE_DIR, "alert-prompt.wav")
        try:
            pcm = voice.to_pcm8k(self.ha.text_to_speech(
                self.tts_engine, ALERT_PROMPT, self.tts_language, self.tts_voice, self.say_name),
                tempo=ALERT_PROMPT_TEMPO)
            os.makedirs(SHARE_DIR, exist_ok=True)
            tmp = path + ".tmp"
            with wave.open(tmp, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(8000)
                w.writeframes(LEAD_SILENCE + pcm)
            os.replace(tmp, path)
            log("alert-call prompt recorded")
        except Exception as e:
            log(f"couldn't record the alert-call prompt (the phone uses a stock one): {type(e).__name__}: {e}")

    def cached_speech(self, text):
        with self.alerts_lock:
            return self.speech_cache.pop(text, None)

    def alert_answered(self):
        """Chris picked up an alert call: count it as "I'm on it" and say what's wrong."""
        with self.alerts_lock:
            alerts = [a for a in self.alerts if time.time() - a["time"] < ALERT_FRESH_SEC]
            self.alerts = []
        if not alerts:
            return "Hi, it's Sifis. Something set off an alert at home, but I don't have the details. Check your notifications."
        for a in alerts:
            try:
                self.ha.fire_event("sifis_alert_answered", {"tag": a["tag"], "ack": a["ack"]})
            except Exception as e:
                log(f"couldn't report the answered call: {type(e).__name__}: {e}")
            if a["ack"]:
                threading.Thread(target=self._refire_ack, args=(a["ack"],), daemon=True).start()
        said = self.alert_speech(alerts)
        what = "; ".join(f"{a['title']}: {a['message']}" for a in alerts)
        with self.brain_lock:
            self.brain.add_note(
                f"Sifis just phoned the owner about an alert ({what}). The owner answered, which counts as "
                "\"I'm on it\" and stops the loud alert. They may ask what's going on or what to do.")
        log(f"alert call answered ({len(alerts)} alert(s))")
        return said

    @staticmethod
    def alert_speech(alerts):
        said = " ".join(f"{a['title']}. {a['message']}" for a in alerts)
        return f"It's Sifis, with an alert. {said} I've marked it as you're on it. What do you need?"

    def prepare_speech(self, text):
        """Make the call audio ahead of time (while the phone rings), so it plays at once."""
        try:
            audio = voice.to_pcm8k(self.ha.text_to_speech(
                self.tts_engine, text, self.tts_language, self.tts_voice, self.say_name))
        except Exception as e:
            log(f"couldn't prepare the alert speech: {type(e).__name__}: {e}")
            return
        with self.alerts_lock:
            self.speech_cache = {text: audio}  # only the latest announcement is kept

    def _refire_ack(self, ack):
        # The automation that raised the alert starts waiting for "I'm on it" only after
        # the alert script hands back, so send it then (twice, in case HA is slow).
        start = time.time()
        for at in ACK_REFIRE:
            time.sleep(max(0, start + at - time.time()))
            try:
                self.ha.fire_event("mobile_app_notification_action", {"action": ack, "source": "sifis_call"})
            except Exception as e:
                log(f"couldn't send I'm on it: {type(e).__name__}: {e}")

    def run(self):
        threading.Thread(target=self.read_stdin, daemon=True).start()
        threading.Thread(target=self.write_alert_prompt, daemon=True).start()
        threading.Thread(target=self.keep_daily_status, daemon=True).start()
        if self.owner:
            try:
                CallServer(self).start()
            except OSError as e:
                log(f"phone calls unavailable: {e}")
        log("started; waiting for Telegram messages")
        while True:
            try:
                updates = self.tg.updates()
            except Exception as e:
                log(f"error reading Telegram: {type(e).__name__}: {e}")
                time.sleep(5)
                continue
            for upd in updates:
                try:
                    if "callback_query" in upd:
                        self.on_callback(upd["callback_query"])
                    elif "message" in upd:
                        self.on_message(upd["message"])
                except Exception as e:
                    log(f"error handling an update: {type(e).__name__}: {e}")
                    chat = (upd.get("message") or {}).get("chat", {}).get("id")
                    if chat and chat == self.chat_id:
                        try:
                            self.tg.send(chat, f"Something went wrong on my side ({type(e).__name__}).")
                        except Exception:
                            pass


if __name__ == "__main__":
    Sifis(load_options()).run()
