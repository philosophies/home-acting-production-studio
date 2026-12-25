"""One Ryzen estimate file. Development trees stay local unless explicitly configured."""
import json
import math
import os
from pathlib import Path
import time
import uuid

DEFAULT = {"blender_set":80, "vp_01_asset_segment":324.3, "vp_02_generate_image":79.5,
           "vp_03_bgswap_segment":143.4, "comfy":8}
MAX_MIN = 30
ROOT = Path(__file__).resolve().parents[1]
if "VP_RYZEN_ROOT" in os.environ:
    ROOT = Path(os.environ["VP_RYZEN_ROOT"])
elif ROOT == Path(r"C:\HomeActingStudio"):
    ROOT = Path(r"\\STUDIO-HOST\D\HomeActingStudio")
FILE = ROOT / "pipeline/ryzen/rates.json"


def read(strict=False):
    try:
        values = json.loads(FILE.read_text("utf-8-sig"))
        if not isinstance(values, dict) or not all(
                type(v) in (float, int) and 0 < v < 1e8 for v in values.values()):
            raise ValueError("invalid timing data")
        return DEFAULT | values
    except (OSError, ValueError):
        if strict:
            raise
        return DEFAULT.copy()


def learn(job, seconds):
    """Serialize across Windows processes and SMB. Never fail completed work over telemetry."""
    import msvcrt
    temp = FILE.with_suffix("." + uuid.uuid4().hex + ".tmp")
    try:
        if not math.isfinite(seconds) or seconds <= 0:
            return
        with FILE.with_suffix(".lock").open("a+b") as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            values = read(strict=True)
            values[job] = max(.1, round(.6*values.get(job, seconds)+.4*seconds, 1))
            temp.write_text(json.dumps(values, indent=1), "utf8")
            for attempt in range(5):
                try:
                    os.replace(temp, FILE)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(.05)
    except (OSError, ValueError) as error:
        print("Timing update skipped:", type(error).__name__)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
