"""Audio conversions with ffmpeg."""

import subprocess


def _ffmpeg(data, *out_args):
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0", *out_args, "pipe:1"],
        input=data, capture_output=True, timeout=60,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.decode(errors='replace')[:200]}")
    return proc.stdout


def to_pcm16k(audio):
    """Any audio (Telegram's OGG/Opus) -> raw 16 kHz mono 16-bit PCM for speech-to-text."""
    return _ffmpeg(audio, "-ac", "1", "-ar", "16000", "-f", "s16le")


def to_ogg_opus(audio):
    """Any audio (MP3 from TTS) -> OGG/Opus, which Telegram shows as a voice note."""
    return _ffmpeg(audio, "-ac", "1", "-c:a", "libopus", "-b:a", "32k", "-f", "ogg")
