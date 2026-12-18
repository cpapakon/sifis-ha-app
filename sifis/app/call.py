"""Phone calls: the Sifis Phone app (Asterisk) streams a call to us over AudioSocket.

AudioSocket frames: 1 byte type, 2 bytes big-endian length, payload.
  0x00 hang up, 0x01 call UUID, 0x10 audio (signed 16-bit, 8 kHz, mono), 0xff error.
Audio comes in 20 ms frames (320 bytes); we send ours back the same way, paced.
"""

import math
import queue
import socket
import struct
import threading
import time
from array import array

import voice

PORT = 9092
ALLOWED_PEERS = {"172.30.32.1", "127.0.0.1"}  # the HA host, where Asterisk runs

FRAME_BYTES = 320           # 20 ms at 8 kHz, 16-bit
FRAME_SEC = 0.02
START_FRAMES = 4            # 80 ms of sound starts an utterance
END_SILENCE_FRAMES = 40     # 800 ms of quiet ends it
PREROLL_FRAMES = 15         # keep 300 ms before speech started
MAX_UTTERANCE_FRAMES = 1000  # 20 s
IDLE_HANGUP_SEC = 90
MAX_CALL_SEC = 20 * 60
MIN_THRESHOLD = 500

GREETING = "Hi, it's Sifis."
ALERT_PREFIX = "a1e7a1e7"   # call IDs of alert calls (the house calling Chris) start with this
BYE_WORDS = ("bye", "goodbye", "good bye", "hang up", "that's all", "that is all")


def log(msg):
    print(f"[sifis] call: {msg}", flush=True)


def rms(frame):
    a = array("h")
    a.frombytes(frame[: len(frame) // 2 * 2])
    if not a:
        return 0.0
    return math.sqrt(sum(x * x for x in a) / len(a))


class Hangup(Exception):
    pass


class Call:
    def __init__(self, sock, sifis):
        self.sock = sock
        self.sifis = sifis
        self.frames = queue.Queue()
        self.closed = threading.Event()
        self.spoken = []  # (text, 8 kHz PCM) of everything Sifis said, for the speech check
        self.send_lock = threading.Lock()
        self.uuid = None

    # --- socket ---------------------------------------------------------------

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("closed")
            buf += chunk
        return buf

    def _reader(self):
        try:
            while not self.closed.is_set():
                kind, length = struct.unpack(">BH", self._recv_exact(3))
                payload = self._recv_exact(length) if length else b""
                if kind == 0x10:
                    self.frames.put(payload)
                elif kind == 0x01:
                    self.uuid = payload.hex()
                elif kind in (0x00, 0xFF):
                    break
        except (OSError, ConnectionError, struct.error):
            pass
        finally:
            self.closed.set()

    def _send(self, kind, payload=b""):
        with self.send_lock:
            self.sock.sendall(struct.pack(">BH", kind, len(payload)) + payload)

    def hang_up(self):
        try:
            self._send(0x00)
        except OSError:
            pass
        self.closed.set()

    # --- audio out ------------------------------------------------------------

    def play(self, pcm8k):
        """Send 8 kHz PCM at real-time pace. Caller audio heard meanwhile is dropped."""
        if len(pcm8k) % FRAME_BYTES:
            pcm8k += b"\0" * (FRAME_BYTES - len(pcm8k) % FRAME_BYTES)
        start = time.monotonic()
        for i in range(0, len(pcm8k), FRAME_BYTES):
            if self.closed.is_set():
                raise Hangup()
            self._send(0x10, pcm8k[i:i + FRAME_BYTES])
            delay = start + (i // FRAME_BYTES + 1) * FRAME_SEC - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        time.sleep(0.15)  # let the tail reach the caller before listening again
        self._drain()

    def say(self, text):
        s = self.sifis
        pcm = s.cached_speech(text) if hasattr(s, "cached_speech") else None
        if pcm is None:
            audio = s.ha.text_to_speech(s.tts_engine, text, s.tts_language, s.tts_voice, s.say_name)
            pcm = voice.to_pcm8k(audio)
        self.spoken.append((text, pcm))
        self.play(pcm)

    def _drain(self):
        while True:
            try:
                self.frames.get_nowait()
            except queue.Empty:
                return

    # --- audio in ---------------------------------------------------------------

    def listen(self):
        """Wait for the caller to say something; return 8 kHz PCM, or None if idle too long."""
        noise = 200.0
        preroll, speech = [], []
        loud = quiet = 0
        idle_deadline = time.monotonic() + IDLE_HANGUP_SEC
        while True:
            if self.closed.is_set():
                raise Hangup()
            try:
                frame = self.frames.get(timeout=0.5)
            except queue.Empty:
                if not speech and time.monotonic() > idle_deadline:
                    return None
                continue
            level = rms(frame)
            threshold = max(MIN_THRESHOLD, noise * 3)
            if not speech:
                preroll.append(frame)
                preroll = preroll[-PREROLL_FRAMES:]
                if level > threshold:
                    loud += 1
                    if loud >= START_FRAMES:
                        speech = list(preroll)
                        quiet = 0
                else:
                    loud = 0
                    noise = 0.95 * noise + 0.05 * level  # track background noise
                    if time.monotonic() > idle_deadline:
                        return None
                continue
            speech.append(frame)
            quiet = quiet + 1 if level <= threshold else 0
            if quiet >= END_SILENCE_FRAMES or len(speech) >= MAX_UTTERANCE_FRAMES:
                return b"".join(speech[:len(speech) - quiet + 5])

    # --- the conversation -------------------------------------------------------

    def run(self):
        threading.Thread(target=self._reader, daemon=True).start()
        started = time.monotonic()
        log("connected")
        try:
            for _ in range(20):  # Asterisk sends the call ID first
                if self.uuid or self.closed.is_set():
                    break
                time.sleep(0.05)
            self.play(b"\0" * FRAME_BYTES * 20)  # 0.4 s of quiet so the first word isn't clipped
            if self.uuid and self.uuid.startswith(ALERT_PREFIX):
                self.say(self.sifis.alert_answered())
            else:
                self.say(GREETING)
            while time.monotonic() - started < MAX_CALL_SEC:
                pcm = self.listen()
                if pcm is None:
                    self.say("I'll let you go. Message me if you need anything.")
                    break
                try:
                    text = self.sifis.ha.speech_to_text(
                        self.sifis.stt_engine, voice.pcm8k_to_pcm16k(pcm), self.sifis.language)
                except Exception as e:
                    log(f"speech-to-text failed: {type(e).__name__}: {e}")
                    self.say("Sorry, I didn't catch that.")
                    continue
                if not text:
                    continue
                log(f"heard {len(text)} chars")
                bye = text.lower().strip(" .!?") in BYE_WORDS
                reply = self.sifis.ask_brain(text, call=True)
                self.say(reply)
                if bye:
                    break
            else:
                self.say("We've been talking a while, so I'm hanging up. Call back any time.")
        except Hangup:
            pass
        except Exception as e:
            log(f"error: {type(e).__name__}: {e}")
        finally:
            self.hang_up()
            try:
                self.sock.close()
            except OSError:
                pass
            log(f"ended after {int(time.monotonic() - started)} s")
            if self.spoken and hasattr(self.sifis, "check_call_speech"):
                threading.Thread(target=self.sifis.check_call_speech, args=(self.spoken,),
                                 daemon=True).start()


class CallServer:
    def __init__(self, sifis, host="0.0.0.0", port=PORT, allowed=ALLOWED_PEERS):
        self.sifis = sifis
        self.allowed = allowed
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind((host, port))
        self.srv.listen(4)
        self.busy = threading.Lock()

    def serve_forever(self):
        log(f"listening for calls on port {self.srv.getsockname()[1]}")
        while True:
            conn, (peer, _) = self.srv.accept()
            if peer not in self.allowed:
                log(f"refused connection from {peer}")
                conn.close()
                continue
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        if not self.busy.acquire(blocking=False):
            log("already on a call; refusing a second one")
            conn.close()
            return
        try:
            Call(conn, self.sifis).run()
        finally:
            self.busy.release()

    def start(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
