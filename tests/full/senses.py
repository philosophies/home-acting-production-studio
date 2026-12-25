"""Ears and eyes for the tests: what a sound says, and what words stand on a picture. Prints JSON.
    senses.py hear FILE...      senses.py read PICTURE...      (Windows' own text reader; nothing leaves the computer)"""
import json, os, subprocess, sys, tempfile
from pathlib import Path

LIVE = Path(os.environ.get("VP_TOOLS_ROOT", r"C:\HomeActingStudio"))
READ = r'''
param($list)
[Console]::OutputEncoding=[Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime];$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime];$null=[Windows.Storage.StorageFile,Windows.Foundation,ContentType=WindowsRuntime]
$m=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function W($o,$t){$k=$m.MakeGenericMethod($t).Invoke($null,@($o));$k.Wait();$k.Result}
$e=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
foreach($f in Get-Content -Encoding UTF8 $list){$s=W ([Windows.Storage.StorageFile]::GetFileFromPathAsync($f)) ([Windows.Storage.StorageFile]);$r=W ($s.OpenAsync(0)) ([Windows.Storage.Streams.IRandomAccessStream])
$d=W ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($r)) ([Windows.Graphics.Imaging.BitmapDecoder]);$b=W ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);$x=W ($e.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult]);"TEXT|$($x.Text)";$r.Dispose()}
'''


def sound(f):
    import numpy as np
    return np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", str(f), "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True, check=True).stdout, np.float32)


def ears():
    from faster_whisper import WhisperModel
    m = WhisperModel("small.en", device="cpu", compute_type="int8", download_root=str(LIVE / "selftape/models/whisper"), local_files_only=True)
    return lambda x: " ".join(s.text.strip() for s in m.transcribe(x, language="en", condition_on_previous_text=False)[0])


def read(files):
    if not files:
        return []
    with tempfile.TemporaryDirectory() as t:
        Path(t, "list.txt").write_text("\n".join(str(Path(f).resolve()) for f in files), "utf-8")
        Path(t, "read.ps1").write_text(READ, "utf-8")
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(Path(t, "read.ps1")), str(Path(t, "list.txt"))], capture_output=True, text=True, encoding="utf-8", errors="replace")
    got = [x[5:].strip() for x in r.stdout.splitlines() if x.startswith("TEXT|")]
    if len(got) != len(files):
        raise RuntimeError("the text reader stopped: " + r.stderr[-400:])
    return got


if __name__ == "__main__":
    what, files = sys.argv[1], sys.argv[2:]
    if what == "hear":
        h = ears()
        out = [h(sound(f)) for f in files]
    else:
        out = read(files)
    print("JSON" + json.dumps(out))
