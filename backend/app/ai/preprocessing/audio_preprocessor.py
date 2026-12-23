import shutil
import subprocess
import wave
from pathlib import Path
from typing import Dict, Any, Tuple
import numpy as np


class AudioPreprocessor:
    @staticmethod
    def _decode_pcm_bytes(frames: bytes, sample_width: int, channels: int) -> np.ndarray:
        if sample_width == 1:
            data = np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0
        elif sample_width == 2:
            data = np.frombuffer(frames, dtype=np.int16).astype(np.float32)
        elif sample_width == 4:
            data = np.frombuffer(frames, dtype=np.int32).astype(np.float32)
        else:
            data = np.frombuffer(frames, dtype=np.int16).astype(np.float32)

        if channels > 1 and len(data) >= channels:
            trim_len = (len(data) // channels) * channels
            data = data[:trim_len].reshape(-1, channels).mean(axis=1)

        max_val = float(np.max(np.abs(data))) if len(data) > 0 else 0.0
        if max_val > 0:
            data = data / max_val
        return data

    @staticmethod
    def load_audio_signal(audio_path: Path) -> Tuple[np.ndarray, int, Dict[str, Any]]:
        """
        Loads WAV audio directly or decodes compressed formats (MP3, M4A, FLAC)
        to mono 16kHz PCM via ffmpeg when available. Never fabricates a signal
        from raw compressed bytes.
        """
        metadata: Dict[str, Any] = {
            "sample_rate": 0,
            "channels": 0,
            "duration_seconds": 0.0,
            "format": audio_path.suffix.upper().replace(".", ""),
            "sample_width": 2,
            "audio_decoded": False,
        }

        try:
            if audio_path.suffix.lower() == ".wav":
                with wave.open(str(audio_path), "rb") as wf:
                    channels = wf.getnchannels()
                    sample_rate = wf.getframerate()
                    sample_width = wf.getsampwidth()
                    n_frames = wf.getnframes()
                    frames = wf.readframes(n_frames)

                    duration = n_frames / sample_rate if sample_rate > 0 else 0.0
                    metadata.update({
                        "channels": channels,
                        "sample_rate": sample_rate,
                        "duration_seconds": round(duration, 2),
                        "sample_width": sample_width,
                        "audio_decoded": True,
                    })
                    data = AudioPreprocessor._decode_pcm_bytes(frames, sample_width, channels)
                    return data, sample_rate, metadata
        except Exception as exc:
            metadata["decode_error"] = str(exc)

        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            try:
                sample_rate = 16000
                proc = subprocess.run(
                    [
                        ffmpeg_bin,
                        "-nostdin",
                        "-i", str(audio_path),
                        "-vn",
                        "-ac", "1",
                        "-ar", str(sample_rate),
                        "-f", "s16le",
                        "-loglevel", "error",
                        "pipe:1",
                    ],
                    capture_output=True,
                    timeout=30,
                    check=True,
                )
                pcm = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32)
                if len(pcm) > 0:
                    max_val = float(np.max(np.abs(pcm)))
                    if max_val > 0:
                        pcm = pcm / max_val
                    metadata.update({
                        "channels": 1,
                        "sample_rate": sample_rate,
                        "duration_seconds": round(len(pcm) / sample_rate, 2),
                        "sample_width": 2,
                        "audio_decoded": True,
                    })
                    return pcm, sample_rate, metadata
            except Exception as exc:
                metadata["decode_error"] = f"ffmpeg decode failed: {exc}"
        else:
            metadata["decode_error"] = "ffmpeg is not installed; only WAV files can be decoded."

        return np.array([], dtype=np.float32), 0, metadata
