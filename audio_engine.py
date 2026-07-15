

from __future__ import annotations

import asyncio
import io
import threading
from dataclasses import dataclass
from typing import Callable, List, Optional

import edge_tts
import numpy as np
import soundfile as sf


@dataclass
class WordBoundary:
    text: str
    start_seconds: float
    duration_seconds: float

    @property
    def end_seconds(self) -> float:
        return self.start_seconds + self.duration_seconds


class TTSAudioEngine:
    def __init__(self, voice: str = "en-US-AriaNeural", rate: str = "+0%"):
        """
        voice: an edge-tts short voice name, e.g. "en-US-AriaNeural".
               Use list_voice_names() to see what's available — this
               replaces the old numeric voice_index, since edge-tts
               voices aren't a stable indexable list the way a local
               SAPI5 voice table was.
        rate:  edge-tts prosody rate string, e.g. "+0%", "-10%", "+15%".
               Kept as a string (not the old pyttsx3 words-per-minute
               int) because that's the format edge-tts's SSML expects.
        """
        self.voice = voice
        self.rate = rate

   
    async def _synthesize_async(self, text: str):
        communicate = edge_tts.Communicate(
            text, self.voice, rate=self.rate, boundary="WordBoundary"
        )

        audio_bytes = bytearray()
        boundaries: List[WordBoundary] = []

        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_bytes.extend(chunk["data"])
            elif chunk["type"] == "WordBoundary":
               
                boundaries.append(
                    WordBoundary(
                        text=chunk["text"],
                        start_seconds=chunk["offset"] / 1e7,
                        duration_seconds=chunk["duration"] / 1e7,
                    )
                )

        if not audio_bytes:
            raise RuntimeError(
                "edge-tts returned no audio data — check network access; "
                "this service requires an internet connection and has no "
                "offline fallback."
            )

        return bytes(audio_bytes), boundaries

    def synthesize(self, text: str):
        """
        Synchronous wrapper: returns (samples, framerate, word_boundaries).

        samples is a mono float32 array normalized to [-1, 1], matching
        what the old _read_wav_mono_normalized used to hand back, so
        downstream amplitude-timeline code doesn't need to change shape.
        """
        mp3_bytes, boundaries = asyncio.run(self._synthesize_async(text))

        samples, framerate = sf.read(io.BytesIO(mp3_bytes), dtype="float32")
        if samples.ndim > 1:
            samples = samples.mean(axis=1)  # downmix to mono, same as before

        return samples, framerate, boundaries

    def list_voice_names(self) -> List[str]:
        async def _list():
            voices = await edge_tts.list_voices()
            return [v["ShortName"] for v in voices]

        return asyncio.run(_list())

    @staticmethod
    def compute_amplitude_timeline(
        samples: np.ndarray,
        framerate: int,
        chunk_ms: int = 40,
        gain: float = 4.0,
    ) -> List[tuple[float, float]]:
        if len(samples) == 0 or framerate == 0:
            return []

        chunk_size = max(1, int(framerate * chunk_ms / 1000))
        timeline: List[tuple[float, float]] = []
        for start in range(0, len(samples), chunk_size):
            chunk = samples[start:start + chunk_size]
            if len(chunk) == 0:
                continue
            rms = float(np.sqrt(np.mean(np.square(chunk))))
            amplitude = min(1.0, rms * gain)
            elapsed = start / framerate
            timeline.append((elapsed, amplitude))

        return timeline

    @staticmethod
    def _due_word_indices(word_boundaries: List["WordBoundary"], next_idx: int, elapsed: float) -> List[int]:
        """Which word indices, starting from next_idx, have finished
        being spoken by `elapsed`. Fires on end_seconds, not
        start_seconds — a word stays fully visible for its whole spoken
        duration .
        """
        due = []
        idx = next_idx
        while idx < len(word_boundaries) and word_boundaries[idx].end_seconds <= elapsed:
            due.append(idx)
            idx += 1
        return due

   
    def play_with_timeline(
        self,
        samples: np.ndarray,
        framerate: int,
        amplitude_timeline: List[tuple[float, float]],
        word_boundaries: List[WordBoundary],
        on_amplitude: Callable[[float], None],
        on_word: Callable[[int], None],
        stop_event: Optional[threading.Event] = None,
    ):
        import sounddevice as sd  
        if len(samples) == 0:
            return

        position = 0  
        amp_idx = 0
        word_idx = 0
        finished = threading.Event()

        def callback(outdata, frames, time_info, status):
            nonlocal position, amp_idx, word_idx

            if stop_event is not None and stop_event.is_set():
                raise sd.CallbackStop()

            chunk = samples[position:position + frames]
            outdata[: len(chunk), 0] = chunk
            if len(chunk) < frames:
                outdata[len(chunk):, 0] = 0.0

            elapsed = position / framerate

            while (
                amp_idx < len(amplitude_timeline)
                and amplitude_timeline[amp_idx][0] <= elapsed
            ):
                on_amplitude(amplitude_timeline[amp_idx][1])
                amp_idx += 1

            
            due_indices = self._due_word_indices(word_boundaries, word_idx, elapsed)
            for idx in due_indices:
                on_word(idx)
            word_idx += len(due_indices)

            position += frames
            if position >= len(samples):
                raise sd.CallbackStop()

        stream = sd.OutputStream(
            samplerate=framerate, channels=1, callback=callback,
            finished_callback=finished.set,
        )
        with stream:
            finished.wait()

        
        while amp_idx < len(amplitude_timeline):
            on_amplitude(amplitude_timeline[amp_idx][1])
            amp_idx += 1
        while word_idx < len(word_boundaries):
            on_word(word_idx)
            word_idx += 1

    def stop(self):
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass