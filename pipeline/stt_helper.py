"""Transcribe audio files with word timings. Runs in the Self-Tape Studio venv (faster-whisper, offline).

  stt_helper.py OUT.json AUDIO [AUDIO ...]
Writes {audio_path: {"segments": [{start, end, text, words: [{start, end, word}]}]}}.
"""
import json, os, subprocess, sys

import numpy as np
from faster_whisper import WhisperModel

MODEL_DIR = os.path.join(os.environ.get("VP_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "selftape", "models", "whisper")


def main():
    out, files = sys.argv[1], sys.argv[2:]
    model = WhisperModel("small.en", device="cpu", compute_type="int8", download_root=MODEL_DIR)
    res = {}
    for p in files:
        # decode with ffmpeg: the bundled PyAV is older than faster-whisper expects
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                             capture_output=True).stdout
        audio = np.frombuffer(raw, np.float32)
        segs, _ = model.transcribe(audio, vad_filter=True, word_timestamps=True, condition_on_previous_text=False)
        res[p] = {"segments": [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
                                "words": [{"start": round(w.start, 2), "end": round(w.end, 2), "word": w.word.strip()}
                                          for w in (s.words or [])]} for s in segs]}
        print("transcribed", p, len(res[p]["segments"]), "segments", flush=True)
    json.dump(res, open(out, "w", encoding="utf-8"), indent=1)


if __name__ == "__main__":
    main()
