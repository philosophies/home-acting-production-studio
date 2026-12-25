"""Taking turns on the graphics card. The Ryzen's render worker, the natural voices and cartoon drawing each hold byte 0 of
render-queue\\studio-gpu.lock while they use it. Drawing can also run on the processor, so it only waits a little.

Standard library only. Without a render-queue folder (the ROG) there is nobody to take turns with.
"""
import os, time

WANTED = "drawing-wants-card"             # while this is fresh, a voice worker with nothing to say lets go (voice_worker.py)


def queue(here):
    return os.environ.get("VP_CARD_QUEUE") or os.path.join(os.path.dirname(os.path.abspath(here)), "render-queue")


class Turn:
    """with Turn(folder, wait) as mine: ... mine is False if something else kept the card for the whole wait."""

    def __init__(self, folder, wait=30):
        self.folder, self.wait, self.handle = folder, wait, None

    def __enter__(self):
        if not os.path.isdir(os.path.join(self.folder, "jobs")):
            return True
        import msvcrt
        wanted = os.path.join(self.folder, WANTED)
        try:
            f = open(os.path.join(self.folder, "studio-gpu.lock"), "a+b", buffering=0)
        except OSError:
            return False                  # can't tell who has the card: leave it alone
        until = time.monotonic() + self.wait
        try:
            while True:
                try:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    self.handle = f
                    return True
                except OSError:
                    if time.monotonic() >= until:
                        f.close()
                        return False
                try:
                    with open(wanted, "w") as fh:
                        fh.write(str(os.getpid()))
                except OSError:
                    pass
                time.sleep(.5)
        finally:
            try:
                os.remove(wanted)
            except OSError:
                pass

    def release(self):
        if self.handle:
            self.handle.close()           # closing lets go, also after a crash
            self.handle = None

    def __exit__(self, *_):
        self.release()
