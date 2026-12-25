"""Qwen3-TTS helper. Runs in C:\\HomeActingStudio\\tts\\venv (called by animate.py).

  tts_helper.py design JOB.json   JOB = {"instruct": str, "text": str, "outs": [wav, ...], "seed": int}
  tts_helper.py lines  JOB.json   JOB = {"voices": {NAME: {"wav": path, "text": str}},
                                         "lines": [{"voice": NAME, "text": str, "out": wav, "seed": int}]}
"""
import json, os, sys, warnings

warnings.filterwarnings("ignore")
import numpy as np
import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel

MODELS = os.path.join(os.environ.get("VP_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tts", "models")
LANG = "English"


def load(name):
    return Qwen3TTSModel.from_pretrained(os.path.join(MODELS, name), device_map="cuda:0", dtype=torch.bfloat16)


def save(wav, sr, out):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    sf.write(out, np.asarray(wav, dtype=np.float32), sr)
    print("wrote", out, f"{len(wav) / sr:.2f}s", flush=True)


def design(job):
    m = load("Qwen3-TTS-12Hz-1.7B-VoiceDesign")
    for i, out in enumerate(job["outs"]):
        torch.manual_seed(job.get("seed", 0) + i)
        wavs, sr = m.generate_voice_design(text=job["text"], instruct=job["instruct"], language=LANG)
        save(wavs[0], sr, out)


def lines(job):
    m = load("Qwen3-TTS-12Hz-1.7B-Base")
    prompts = {}
    for ln in job["lines"]:
        v = ln["voice"]
        if v not in prompts:
            ref = job["voices"][v]
            prompts[v] = m.create_voice_clone_prompt(ref_audio=ref["wav"], ref_text=ref["text"])
        torch.manual_seed(ln.get("seed", 0))
        wavs, sr = m.generate_voice_clone(text=ln["text"], language=LANG, voice_clone_prompt=prompts[v])
        save(wavs[0], sr, ln["out"])


if __name__ == "__main__":
    cmd, path = sys.argv[1], sys.argv[2]
    {"design": design, "lines": lines}[cmd](json.load(open(path, encoding="utf-8")))
