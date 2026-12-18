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


def pcm8k_to_pcm16k(pcm8k):
    """Phone audio (8 kHz PCM) -> 16 kHz PCM for speech-to-text."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", "8000", "-ac", "1",
         "-i", "pipe:0", "-ar", "16000", "-f", "s16le", "pipe:1"],
        input=pcm8k, capture_output=True, timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.decode(errors='replace')[:200]}")
    return proc.stdout


def to_pcm8k(audio, tempo=1.0):
    """Any audio (MP3 from TTS) -> 8 kHz mono PCM for a phone call.

    tempo below 1 slows the speech down without changing its pitch.
    """
    extra = ["-af", f"atempo={tempo:.2f}"] if tempo != 1.0 else []
    return _ffmpeg(audio, *extra, "-ac", "1", "-ar", "8000", "-f", "s16le")
