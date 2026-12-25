"""Natural reader voices (Qwen3-TTS CustomVoice) for the Self-Tape Studio.

Runs in the Qwen3 environment (..\\tts\\venv), started by app.py, never by hand:

  voice_worker.py JOB.json
  JOB = {"model": dir, "items": [{"key", "text", "speaker", "instruct", "out"}, ...]}

Prints one line per item: "done KEY" or "fail KEY reason", then "jobdone RC" (0 finished,
3 graphics card busy: app.py tries again later, 1 anything else).

After a job it stays loaded for IDLE seconds, reading further JOB.json paths on stdin (loading
the model takes about 45 s on the Ryzen), then exits so the graphics card is free again for
render jobs. On cards without fast bf16 (the Ryzen's
RTX 2070 SUPER) it runs in fp16.
"""
import json, os, sys, time, urllib.request, warnings

os.environ.setdefault("HF_HUB_OFFLINE", "1")
warnings.filterwarnings("ignore")

NEED_GB = 5.0          # model + speech tokenizer + working memory, measured on the ROG
BATCH = 8
IDLE = 150             # seconds to stay loaded waiting for the next job
MODEL = None
FOLDER = None          # the render queue, when this computer has one


def say(*a):
    print(*a, flush=True)


def free_gb(torch):
    free, _ = torch.cuda.mem_get_info()
    return free / 2**30


def ask_comfy_to_unload():
    """The Ryzen's render worker keeps ComfyUI models in VRAM between jobs; ask it to let go, but never mid-render."""
    try:
        q = json.loads(urllib.request.urlopen("http://127.0.0.1:8188/queue", timeout=5).read())
        if q.get("queue_running") or q.get("queue_pending"):
            return False
    except Exception:
        return False  # no ComfyUI here: nothing to unload
    req =urllib.request.Request("http://127.0.0.1:8188/free", data=b'{"unload_models":true,"free_memory":true}',
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=5).read()
        return True
    except Exception:
        return False


def run_job(path):
    global MODEL
    job = json.load(open(path, encoding="utf-8"))
    items = [i for i in job["items"] if not os.path.exists(i["out"])]
    if not items:
        return 0
    import torch
    if MODEL is None:
        rc = load(torch, job["model"])
        if rc:
            return rc
    return render(torch, MODEL, items)


def wait_for_card(torch, need):
    """0 when the graphics card has room, 3 when it's busy, 1 when there is none."""
    if not torch.cuda.is_available():
        say("error no CUDA graphics card")
        return 1
    if free_gb(torch) < need and ask_comfy_to_unload():
        for _ in range(10):
            time.sleep(2)
            if free_gb(torch) >= need:
                break
    if free_gb(torch) < need:
        say(f"busy only {free_gb(torch):.1f} GB free on the graphics card")
        return 3
    return 0


def load(torch, model_dir):
    global MODEL
    rc = wait_for_card(torch, NEED_GB)
    if rc:
        return rc

    import numpy as np
    import soundfile as sf
    from qwen_tts import Qwen3TTSModel
    dtype = torch.bfloat16 if torch.cuda.get_device_capability()[0] >= 8 else torch.float16
    if os.environ.get("VP_VOICE_DTYPE") == "fp16":
        dtype = torch.float16
    t0 = time.time()
    MODEL = Qwen3TTSModel.from_pretrained(model_dir, device_map="cuda:0", dtype=dtype)
    say(f"loaded {str(dtype).split('.')[-1]} in {time.time() - t0:.0f}s")
    return 0


def render(torch, m, items):
    import numpy as np
    import soundfile as sf

    items.sort(key=lambda i: len(i["text"]))       # similar lengths batch with less padding
    for b in range(0, len(items), BATCH):
        batch = items[b:b + BATCH]
        t = time.time()
        try:
            torch.manual_seed(11)
            wavs, sr = m.generate_custom_voice(text=[i["text"] for i in batch], speaker=[i["speaker"] for i in batch],
                                               language=["English"] * len(batch), instruct=[i["instruct"] for i in batch])
        except Exception as e:
            for i in batch:
                say("fail", i["key"], type(e).__name__, str(e)[:200].replace("\n", " "))
            continue
        for i, w in zip(batch, wavs):
            w = np.asarray(w, dtype=np.float32)
            if not len(w) or not np.isfinite(w).all() or np.abs(w).max() < 1e-4:
                say("fail", i["key"], "silent or broken audio")
                continue
            os.makedirs(os.path.dirname(i["out"]), exist_ok=True)
            tmp = i["out"] + ".part.wav"
            sf.write(tmp, w, sr)
            os.replace(tmp, i["out"])
            say("done", i["key"], f"{len(w) / sr:.1f}s")
        say(f"batch of {len(batch)} in {time.time() - t:.1f}s")
    return 0


def acquire_gpu(folder, timeout=8):
    """Take the same Windows byte-range lock as the render worker, before importing torch."""
    import msvcrt
    f = open(os.path.join(folder, 'studio-gpu.lock'), 'a+b', buffering=0)
    deadline = time.monotonic() + timeout
    while True:
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return f  # closing the handle also releases the lock on a crash
        except PermissionError:
            if time.monotonic() >= deadline:
                f.close()
                return None
            time.sleep(0.25)


def render_waiting(folder):
    if not folder:
        return False
    try:  # a cartoon is waiting to be drawn (pipeline/card.py); a leftover request from a crash goes stale
        if time.time() - os.path.getmtime(os.path.join(folder, 'drawing-wants-card')) < 10:
            return True
    except OSError:
        pass
    with os.scandir(os.path.join(folder, 'jobs')) as entries:
        return any(e.name.lower().endswith('.json') for e in entries)


def main(first, folder=None, run=None):
    import queue, threading
    jobs = queue.Queue()

    def read_jobs():  # raw reads on the pipe: sys.stdin's lock can deadlock imports that peek at stdin
        buf = b""
        while True:
            try:
                chunk = os.read(0, 4096)
            except OSError:
                chunk = b""
            if not chunk:
                jobs.put(None)
                return
            buf += chunk
            while b"\n" in buf:
                ln, buf = buf.split(b"\n", 1)
                if ln.strip():
                    jobs.put(ln.decode("utf-8", "replace").strip())

    reader = None
    path = first
    while path:
        try:
            rc = (run or run_job)(path)
        except Exception as e:
            say("error", type(e).__name__, str(e)[:300].replace("\n", " "))
            rc = 1
        say("jobdone", rc)
        if rc:
            return rc
        if reader is None:  # only once the model is loaded and every import is done
            reader = threading.Thread(target=read_jobs, daemon=True)
            reader.start()
        deadline = time.monotonic() + IDLE
        while True:
            if render_waiting(folder):
                say("yield to render")
                return 3
            try:
                path = jobs.get(timeout=1)
                break
            except queue.Empty:
                if time.monotonic() >= deadline:
                    say("idle exit")
                    return 0
    return 0


def start(run=None):
    global FOLDER
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'render-queue')
    if not os.path.isdir(os.path.join(folder, 'jobs')):
        sys.exit(main(sys.argv[1], run=run))
    guard = acquire_gpu(folder)
    if guard is None:
        say("jobdone", 3)
        sys.exit(3)
    FOLDER = folder
    # Keep the handle alive until process exit, including CUDA shutdown.
    sys.exit(main(sys.argv[1], folder, run))


if __name__ == "__main__":
    start()
