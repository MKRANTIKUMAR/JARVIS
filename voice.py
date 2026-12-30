import re
import sys
import threading

import numpy as np

from config import WHISPER_CACHE

WHISPER_MODEL_SIZE = "base.en"
WHISPER_DEVICE = "cpu"
WHISPER_COMPUTE = "int8"

# ---------------------------------------------------------------------------
# Audio config
# ---------------------------------------------------------------------------
SAMPLE_RATE = 16000

# Maximum recording time
RECORD_SECONDS = 8  # hard maximum; silence detection usually ends recording sooner

# Small chunks make mode changes and end-of-utterance detection responsive.
RECORD_CHUNK_SECONDS = 0.10

SILENCE_THRESH = 0.01
END_SILENCE_SECONDS = 0.75
NO_SPEECH_TIMEOUT_SECONDS = 1.5
MIN_SPEECH_SECONDS = 0.25
FOLLOW_UP_SECONDS = 5.0

# Match an addressed utterance only. A mention mid-sentence never wakes JARVIS.
_WAKE = re.compile(r"^\s*hey[\s,!.?:\u2013\u2014-]+jarvis(?=$|[\s,!.?:;\u2013\u2014-])"
                   r"[\s,!.?:;\u2013\u2014-]*", re.IGNORECASE)


def wake_command(text):
    """Return None for background speech, '' for the wake phrase alone."""
    match = _WAKE.match(text or "")
    if not match:
        return None
    return text[match.end():].strip().rstrip(".!?").strip()

_whisper_model = None
_tts_engine = None
_tts_lock = threading.Lock()


def get_whisper_model():
    """Only initialize Whisper when there is speech to transcribe."""
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel

        options = dict(device=WHISPER_DEVICE, compute_type=WHISPER_COMPUTE,
                       download_root=str(WHISPER_CACHE))
        try:
            _whisper_model = WhisperModel(WHISPER_MODEL_SIZE, local_files_only=True, **options)
        except FileNotFoundError:
            _whisper_model = WhisperModel(WHISPER_MODEL_SIZE, **options)
    return _whisper_model


def speak(text):
    """Use the same offline Windows voice in the assistant and standalone tests."""
    global _tts_engine
    import pyttsx3

    with _tts_lock:
        if _tts_engine is None:
            _tts_engine = pyttsx3.init("sapi5")
            _tts_engine.setProperty("rate", 180)
            _tts_engine.setProperty("volume", 1.0)
        _tts_engine.say(text)
        _tts_engine.runAndWait()


# ---------------------------------------------------------------------------
# Mic listing
# ---------------------------------------------------------------------------
def list_mics():
    import soundcard as sc

    print("Available microphones:")

    for i, mic in enumerate(sc.all_microphones()):
        print(f"  [{i}] {mic.name}")


# ---------------------------------------------------------------------------
# Recording
# ---------------------------------------------------------------------------
def record_audio(
    seconds=RECORD_SECONDS,
    stop_event=None,
    debug=False,
    speech_timeout=NO_SPEECH_TIMEOUT_SECONDS,
):
    """
    Record audio in small chunks.

    The important part is that stop_event is checked every
    RECORD_CHUNK_SECONDS instead of waiting for the complete
    recording duration.

    This allows F9/F10 to interrupt voice recording almost instantly.
    """

    import soundcard as sc

    mic = sc.default_microphone()

    if debug:
        print(f"[debug] recording from: {mic.name}")

    chunks = []

    total_frames = int(SAMPLE_RATE * seconds)
    chunk_frames = int(
        SAMPLE_RATE * RECORD_CHUNK_SECONDS
    )

    recorded_frames = 0
    speech_started = False
    silent_frames_after_speech = 0
    end_silence_frames = int(SAMPLE_RATE * END_SILENCE_SECONDS)
    no_speech_frames = int(SAMPLE_RATE * speech_timeout)
    minimum_speech_frames = int(SAMPLE_RATE * MIN_SPEECH_SECONDS)

    try:
        with mic.recorder(
            samplerate=SAMPLE_RATE,
            channels=1
        ) as recorder:

            while recorded_frames < total_frames:
                # Check mode-change / stop request BEFORE recording.
                if stop_event is not None and stop_event.is_set():
                    if debug:
                        print("[debug] recording interrupted")
                    break

                remaining_frames = total_frames - recorded_frames
                frames_to_record = min(chunk_frames, remaining_frames)
                audio_chunk = recorder.record(numframes=frames_to_record)
                flattened = audio_chunk.flatten()
                chunks.append(flattened)
                recorded_frames += frames_to_record

                # End after a short silence following speech instead of always
                # waiting for the full 8-second recording window.
                chunk_rms = float(np.sqrt(np.mean(flattened ** 2))) if len(flattened) else 0.0
                if chunk_rms >= SILENCE_THRESH:
                    if not speech_started:
                        # Keep a short lead-in without padding a short wake phrase
                        # with seconds of silence or using up the command window.
                        chunks = chunks[-4:]
                        recorded_frames = sum(len(chunk) for chunk in chunks)
                    speech_started = True
                    silent_frames_after_speech = 0
                elif speech_started:
                    silent_frames_after_speech += frames_to_record
                elif recorded_frames >= no_speech_frames:
                    if debug:
                        print("[debug] no speech detected; ending recording")
                    return None

                if (
                    speech_started
                    and recorded_frames >= minimum_speech_frames
                    and silent_frames_after_speech >= end_silence_frames
                ):
                    if debug:
                        print("[debug] end of speech detected")
                    break

                # Check again AFTER each chunk.
                if stop_event is not None and stop_event.is_set():
                    if debug:
                        print("[debug] recording interrupted")
                    break

    except Exception as error:
        print(f"[record error] {error}")
        return None

    if not chunks:
        return None

    return np.concatenate(chunks)


# ---------------------------------------------------------------------------
# Silence detection
# ---------------------------------------------------------------------------
def is_silent(
    audio,
    threshold=SILENCE_THRESH
):
    if audio is None or len(audio) == 0:
        return True

    rms = np.sqrt(
        np.mean(audio ** 2)
    )

    return rms < threshold


# ---------------------------------------------------------------------------
# Listen
# ---------------------------------------------------------------------------
def listen(
    stop_event=None,
    debug=False,
    *,
    speech_timeout=NO_SPEECH_TIMEOUT_SECONDS,
):
    """
    Record audio and transcribe with Whisper.

    stop_event allows main.py to interrupt recording
    immediately when F9/F10 changes the mode.
    """

    # ---------------------------------------------------------------
    # Don't start if mode has already changed
    # ---------------------------------------------------------------
    if (
        stop_event is not None
        and stop_event.is_set()
    ):
        return None

    if debug:
        print("\nListening...")

    try:

        # -----------------------------------------------------------
        # INTERRUPTIBLE RECORDING
        # -----------------------------------------------------------
        audio = record_audio(
            seconds=RECORD_SECONDS,
            stop_event=stop_event,
            debug=debug,
            speech_timeout=speech_timeout,
        )

        # -----------------------------------------------------------
        # Mode changed while recording
        # -----------------------------------------------------------
        if (
            stop_event is not None
            and stop_event.is_set()
        ):
            return None

        if audio is None:
            return None

        if is_silent(audio):

            if debug:
                print(
                    "[debug] silence detected — "
                    "nothing to transcribe"
                )

            return None

        if debug:

            rms = np.sqrt(
                np.mean(audio ** 2)
            )

            print(
                f"[debug] audio captured, "
                f"rms={rms:.4f}"
            )

        # -----------------------------------------------------------
        # Whisper transcription
        # -----------------------------------------------------------
        model = get_whisper_model()
        if stop_event is not None and stop_event.is_set():
            return None
        segments, _ = model.transcribe(
            audio,
            language="en",
            beam_size=1,
            best_of=1,
            condition_on_previous_text=False,
            vad_filter=True,
            vad_parameters=dict(
                min_silence_duration_ms=250
            )
        )

        # -----------------------------------------------------------
        # Check mode again after Whisper
        # -----------------------------------------------------------
        if (
            stop_event is not None
            and stop_event.is_set()
        ):
            return None

        text = " ".join(
            seg.text.strip()
            for seg in segments
        ).strip()

        if stop_event is not None and stop_event.is_set():
            return None

        # The caller decides whether the utterance was addressed to JARVIS.
        # Never echo ambient transcripts to the console.
        return text or None

    except Exception as error:

        print(
            "Voice error:",
            error
        )

        return None


# ---------------------------------------------------------------------------
# Standalone test
# ---------------------------------------------------------------------------
if __name__ == "__main__":

    if "--list-mics" in sys.argv:

        list_mics()

    elif "--test-speak" in sys.argv:

        print("Testing TTS...")

        speak(
            "Hello, I am JARVIS. "
            "Voice system is online."
        )

    else:

        print("Start with 'Hey Jarvis' to test recognition. Press Ctrl+C to stop.")
        while True:
            text = wake_command(listen())
            if text is not None:
                print("Wake phrase recognized.", text)
