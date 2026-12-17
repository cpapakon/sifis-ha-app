"""Minimal Telegram Bot API client (long polling)."""

import requests


class Telegram:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}"
        self.file_base = f"https://api.telegram.org/file/bot{token}"
        self.session = requests.Session()
        self.offset = None

    def _call(self, method, http_timeout=40, **payload):
        r = self.session.post(f"{self.base}/{method}", json=payload, timeout=http_timeout)
        data = r.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram {method} failed: {data.get('description')}")
        return data["result"]

    def updates(self):
        params = {"timeout": 30, "allowed_updates": ["message", "callback_query"]}
        if self.offset is not None:
            params["offset"] = self.offset
        result = self._call("getUpdates", http_timeout=45, **params)
        if result:
            self.offset = result[-1]["update_id"] + 1
        return result

    def send(self, chat_id, text, buttons=None):
        text = text.strip() or "(no reply)"
        sent = None
        for i in range(0, len(text), 4000):
            payload = {"chat_id": chat_id, "text": text[i:i + 4000]}
            if buttons and i + 4000 >= len(text):
                payload["reply_markup"] = {"inline_keyboard": buttons}
            sent = self._call("sendMessage", **payload)
        return sent

    def typing(self, chat_id, action="typing"):
        try:
            self._call("sendChatAction", chat_id=chat_id, action=action)
        except Exception:
            pass

    def download(self, file_id):
        info = self._call("getFile", file_id=file_id)
        r = self.session.get(f"{self.file_base}/{info['file_path']}", timeout=60)
        r.raise_for_status()
        return r.content

    def send_voice(self, chat_id, ogg):
        r = self.session.post(f"{self.base}/sendVoice", data={"chat_id": chat_id},
                              files={"voice": ("sifis.ogg", ogg, "audio/ogg")}, timeout=60)
        data = r.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram sendVoice failed: {data.get('description')}")
        return data["result"]

    def answer_callback(self, callback_id, text=""):
        self._call("answerCallbackQuery", callback_query_id=callback_id, text=text)

    def edit(self, chat_id, message_id, text):
        self._call("editMessageText", chat_id=chat_id, message_id=message_id, text=text[:4000])
