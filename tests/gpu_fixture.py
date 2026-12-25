import sys, time, os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'selftape'))
from voice_worker import acquire_gpu, render_waiting
folder=Path(sys.argv[1])
guard=acquire_gpu(folder,0)
if sys.argv[2]=='blocked':
    assert guard is None
else:
    assert guard and not render_waiting(folder)
    (folder/'ready').touch()
    deadline=time.monotonic()+10
    while not render_waiting(folder):
        assert time.monotonic()<deadline
        time.sleep(.05)
    os._exit(0)
