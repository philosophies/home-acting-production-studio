"""Does the suite still catch the bugs people have met? Each one is put back into a disposable copy, and its test has to fail.

    python tests/full/bugs.py [--together 4] [NAME ...]

First every check runs without a bug and has to pass: a check that fails anyway notices nothing.
A bug that is put back and not noticed is a hole in the suite: this says which. Add every new bug here, with the test that found it."""
import concurrent.futures as cf, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGE, EDIT, APP, QUEUE, BAR, LOOKS = "selftape/index.html", "selftape/editor.html", "selftape/app.py", "pipeline/rogqueue.py", "selftape/project-bar.js", "selftape/studio.css"
PEOPLE, KNOWN, FLOWS, SIGN = "people.cjs", "known.cjs", "flows.cjs", "signin.cjs"
# name: (what she would see, the check that has to notice it, [(file, as it is now, as it was)], (test, *parts), extra settings)
BUGS = {
    "old-voice": ("a changed voice isn't noticed in a cartoon", r"saved voice was changed", [(APP, "            return a[1] != b[1]\n", "            return False\n")], ("journeys.py", "voices"), {}),
    "open-page-voice": ("an open cartoon doesn't hear of the changed voice", r"saved voice was changed", [(PAGE, "revoiced=!!at&&at!==voicesAt;", "revoiced=false;")], ("journeys.py", "voices"), {}),
    "voice-too-late": ("a film arrives in the voice she had just replaced", r"voice_changed", [(QUEUE, "        return {c for c, t in changed.items() if t >= since}\n", "        return set()\n")], ("test_kept_work.py",), {}),
    "stop-vanishes": ("the way to stop recording disappears", r"Stop", [(PAGE, "if(pressing||recording)return void", "if(pressing)return void"), (PAGE, "show();const tick=setInterval(show,250);", "show();const tick=0;")], (FLOWS,), {"VP_VIEW": "desktop", "VP_FLOWS": "cartoon"}),
    "name-overwritten": ("a name she typed is replaced by a late answer", r"casting copy stays as typed", [(PAGE, "if(!$('castName').dataset.typed)$('castName').value", "$('castName').value")], (PEOPLE, "late"), {}),
    "wrong-scene": ("what she types lands in the scene she just left", r"early typing", [(PAGE, "$('scene').inert=id!=='new'&&id!==S.id;", "$('scene').inert=false;")], (PEOPLE, "early"), {}),
    "read-on": ("faces are lost when she doesn't wait for the reading", r"its faces still come", [(PAGE, "if(plan.reading)try{sessionStorage.setItem('vp-read-on'", "if(false)try{sessionStorage.setItem('vp-read-on'")], ("journeys.py", "cast"), {}),
    "reserved-take": ("a button leads to an edit that can't use this take", r"edit: expected false", [(PAGE, "$('tkEdit').hidden=!!t.reserved;$('tkReserved').hidden=!t.reserved;", "$('tkEdit').hidden=false;")], (KNOWN, "takes"), {}),
    "silent-sign-in": ("the sign-in runs out and nothing says so", r"PIN|sign|says", [(BAR, "signedOut(r.status === 401);", "void 0;")], (SIGN,), {"VP_TEST_PIN": "2468"}),
    "words-not-retried": ("words typed while the Studio restarts are never sent", r"arrive by themselves", [(PAGE, "if(again&&!saveT)saveScene(5000)", "")], (PEOPLE, "restart"), {}),
    "two-devices": ("the second device wipes what the first one wrote", r"refused and says so", [(PAGE, "if(r.status===409){sceneClash(d);return}", "if(r.status===409){S.rev=d.rev;saveScene(0);return}")], (PEOPLE, "devices"), {}),
    "twice": ("a double click makes two", r"copy of a cartoon", [(PAGE, "toast(`Saved as “${esc(x.title)}”. You’re in the new one now.`);", "{fetch(`/api/make/${pj.id}/copy`,{method:'POST',body:JSON.stringify({revision:pj.revision,title:'again'})});toast('Saved')}")], (PEOPLE, "twice"), {}),
    "typed-as-code": ("what she types becomes part of the page", r"run as code|stays in shape", [(PAGE, "const esc=", "const esc=s=>String(s??''),_esc=")], (PEOPLE, "odd"), {}),
    "timeline-refuses": ("after a title, the timeline refuses every trim", r"a trim after", [("selftape/editor.html", "current.plan.clips,current.plan.tracks]):null;", "current.plan]):null;")], (PEOPLE, "mixed"), {}),
    "squeezed-picture": ("the jobs strip leaves no room for the film on a laptop", r"one job and a button for the rest", [(BAR, "classList.contains('laptop') ? 1 : Math.max", "classList.contains('nolaptop') ? 1 : Math.max")], ("journeys.py", "jobs"), {}),
    "slow-open": ("a cartoon with many voices takes ten seconds to open", r"no_program_for_each_voice", [("pipeline/animate_script.py", "    if had and had[0] == mark:\n", "    if False:\n"), ("pipeline/animate_script.py", "        with wave.open(path, \"rb\") as w:\n", "        with wave.open(\"\", \"rb\") as w:\n")], ("test_sound_length.py",), {}),
    "small-link": ("a link only the live address shows is too small to tap", r"devlink", [(PAGE, ".devlink:not([hidden]){display:inline-flex;align-items:center;min-height:44px}", ".devlink:not([hidden]){display:inline-block}")], ("screens.cjs",), {}),
    "old-cartoon-stays": ("Make the picture, then another cartoon: the first one stays on the screen", r"only its own things", [(PAGE, "  if(keep&&location.hash!=='#project/'+id)return;", "  ")], (PEOPLE, "leave"), {}),
    "take-hangs": ("Check it again, then another take: that one never opens", r"only its own things|stays Home", [(PAGE, "  if(location.hash!=='#take/'+id)return;                   // a late answer about a take she already left\n", "")], (PEOPLE, "leave"), {}),
    "pulled-into-copy": ("she is somewhere else, and the finished copy opens anyway", r"only its own things|stays Home", [(PAGE, "    if(goFrom(from,'#project/'+x.id,`The copy is ready", "    location.hash='#project/'+x.id;if(goFrom(from,'#project/'+x.id,`The copy is ready")], (PEOPLE, "leave"), {}),
    "faint-waiting": ("the line of a job that waits can't be read in some looks", r"every word can be read", [(LOOKS, "html[data-look] body .vp-jobs .vp-wait{opacity:1;color:var(--c-page-mute,var(--c-mute))}", "html[data-look] body .vp-jobs .vp-wait{opacity:1;color:var(--c-line)}")], ("looks.cjs",), {}),
    "no-line-button": ("Line! is not there while the scene runs", r"Line! shows it|starts with her line", [(LOOKS, "#scene:not(.running) :is(#stop,.runbar .live){display:none}", "#scene :is(#stop,.runbar .live){display:none}")], ("rehearse.cjs",), {}),
    "hidden-lines-shown": ("her hidden lines stay readable in the script beside the rehearsal", r"hidden lines are hidden", [(PAGE, "$('hide').addEventListener('change',paintScript);", "")], ("book.cjs",), {}),
    "unsaved-unseen": ("work isn't saved, and the step she is on doesn't say so", r"unsaved work says so", [(PAGE, "  if(bad)$('trouble').append(line);else $('title').after(line);", "  $('title').after(line);")], ("book.cjs",), {}),
    "empty-recording": ("the microphone gave nothing, and she is offered an empty recording to keep", r"without any sound|no empty recording", [(PAGE, "if(noSound(blob)){lineNotice(NO_SOUND);openProj(id,true);return}", "")], (PEOPLE, "mic"), {}),
    "header-only": ("the microphone gave only the first bytes of a file, and that is kept as a recording", r"sound|recording", [(PAGE, "noSound=b=>b.size<400;", "noSound=b=>!b.size;")], (PEOPLE, "mic"), {}),
    "title-glued": ("the Studio writes its own title under her cursor, and hers is glued to it", r"new scene: typed after", [(PAGE, "if(document.activeElement!==e)return put();", "return put();")], (PEOPLE, "late"), {}),
    "asks-for-the-gone": ("the page keeps asking for a take that is being deleted, and jumps away early", r"being deleted is not asked", [(PAGE, "clearTimeout(takeT);takeGoing=takeId;", "")], (PEOPLE, "late"), {}),
    "late-window": ("a window she asked for earlier opens on top of the one she is in", r"late|on top|window", [(PAGE, "return()=>location.hash===at&&topWindow()===on};", "return()=>true};")], (PEOPLE, "windows"), {}),
    "stuck-window": ("Esc does nothing while a script is being read", r"Esc|clos", [(PAGE, "dialog.oncancel=e=>{if(making)e.preventDefault()};", "dialog.oncancel=e=>{if(busy)e.preventDefault()};")], (PEOPLE, "windows"), {}),
    "number-lost": ("after a title's words, the first number she types is gone", r"next box lands there", [(EDIT, "item.text=area.value;dirty();drawAfter(drawText)}", "item.text=area.value;dirty();drawText()}")], (PEOPLE, "next"), {}),
    "board-off": ("a click in the storyboard right after a new title does nothing", r"next box lands there|both kept", [(PAGE, "$('pjTitle').oninput=()=>{pjEdited=true;fitPj()};", "$('pjTitle').oninput=()=>{pjEdited=true;$('pjBoard').inert=true;fitPj()};")], (PEOPLE, "next"), {}),
    "wrong-clip": ("after Move earlier, the next change goes to another clip", r"second clip first", [(EDIT, " if(moved>=0)head=", " if(false)head=")], ("things.cjs", "laptop", "edit"), {"VP_THING": "second clip first"}),
    "press-undone": ("a timeline button pressed right after a fade is undone again", r"second clip first", [(EDIT, "addEventListener('click',drawWaiting,true);", "")], ("things.cjs", "laptop", "edit"), {"VP_THING": "second clip first"}),
    "word-to-the-reader": ("she says a word and is told she missed it", r"test_only_her_voice", [(APP, "    if n * m > 60_000_000:", "    if True:")], ("test_lines.py",), {}),
    "film-without-name": ("a finished film is announced with a row of letters and digits", r"cut two videos.*there is no .Open it. to be seen", [("pipeline/studio_jobs.py", "    if j.get(\"export\"):\n        plan", "    if False:\n        plan")], ("things.cjs", "laptop", "edit"), {"VP_THING": "cut two videos"}),
    "film-unsaid": ("a film that is ready quickly is never announced", r"still announced", [(BAR, "mem.active[d.id] = {label: d.show || d.label || ''}; ", "")], (PEOPLE, "notices"), {}),
    "film-pushed-out": ("check cards push the finished film out of sight", r"push the film", [(BAR, "/^\\/#take\\//.test(n.open || '')", "false")], (PEOPLE, "notices"), {}),
    "under-the-notice": ("the last things on a page stay under the notice about Dad's Laptop", r"stays under", [(BAR, "document.body.style.marginBottom = d.offsetHeight + 24 + 'px';", "")], (PEOPLE, "notices"), {}),
    "every-step": ("on a laptop every step of a scene is open at once", r"shows its own work only", [(LOOKS, "#scene .st{display:none}", "")], ("book.cjs",), {}),
    "buttons-under-buttons": ("Restore unsaved changes pushes a button of the editor under Redo", r"covered by something", [(LOOKS, "body.laptop #vloPanel #vloRestore:not([hidden]){position:absolute;", "body.laptop #vloPanel #vloRestore:not([hidden]){")], ("screens.cjs",), {}),
    "preview-cut-off": ("in a low window the timeline covers Full-screen preview", r"covered by something.*expandPreview", [(LOOKS, "@media screen and (max-height:640px){body.laptop #previewCard", "@media screen and (max-height:64px){body.laptop #previewCard")], ("screens.cjs",), {}),
    "typing-wiped": ("the storyboard is redrawn under her cursor", r"keep every letter", [(PAGE, "a.matches('input[type=text],textarea'))return paintPics();", "false)return paintPics();")], (PEOPLE, "typing"), {"VP_WEATHER": "busy"}),
    "rehearsal-lost": ("the browser closes in the middle of a rehearsal, and it is gone", r"Home says a rehearsal is still", [(PAGE, "r.chunks.push(e.data);r.kept.add(e.data)", "r.chunks.push(e.data)")], ("kept.cjs",), {}),
    "jump-wiped": ("a title typed right after jumping to another scene is wiped", r"nothing can be typed until", [(PAGE, "if(location.hash==='#scene/'+id||!location.hash.startsWith('#scene/'))$('scene').inert=false;", "$('scene').inert=false;")], ("kept.cjs", "jump"), {}),
    "place-in-copy": ("a casting copy says where it was filmed", r"no_place_in_the_copy", [("pipeline/actor.py", '            "-map_metadata", "-1", ', '            ')], ("test_casting_copies.py",), {}),
    "copy-replaced": ("a third take of a scene replaces the casting copy of another take", r"never_over_the_copy", [(APP, "names[owners.index(tid) if tid in owners else owners.index(None) if None in owners else 3]", "names[1 if owners[0] not in (None, tid) else 0]"), ("pipeline/actor.py", '        if owner != t["id"]:\n', "        if False:\n")], ("test_casting_copies.py",), {}),
    "pins-at-once": ("many PINs tried at the same moment are not counted", r"forty_at_once", [(APP, "        with _pin_lock:  ", "        import contextlib; time.sleep(.05)\n        with contextlib.nullcontext():  "), (APP, "                count, until = count + 1, 0\n", "                count, until = count + 1, 0; time.sleep(.05)\n")], ("test_sign_in.py",), {}),
    "name-goes-nowhere": ("the name at the top of the page no longer leads Home", r"front page by its name", [(BAR, "name.href='/#home'", "name.href='#'")], ("things.cjs", "laptop", "projects"), {"VP_THING": "front page by its name"}),
    "other-website": ("a page of another website changes things in the Studio", r"another_website", [(APP, "        if self.elsewhere():\n", "        if False:\n")], ("test_sign_in.py",), {}),
}


def put_back(root, name=None):
    """Called by box.py and cartoon_studio.py on their own copy."""
    name = name or os.environ.get("VP_BUG")
    for rel, now, was in BUGS[name][2] if name else ():
        f = Path(root) / rel
        s = f.read_bytes().decode("utf8").replace("\r\n", "\n")
        assert s.count(now) == 1, f"{name}: {rel} has changed, so this bug can't be put back ({s.count(now)}): {now[:60]}"
        f.write_bytes(s.replace(now, was).encode("utf8"))


def check(name, bug=True):
    what, sign, _, (test, *parts), env = BUGS[name]
    tmp = None
    if test.startswith("test_"):                             # these read the code where it stands, so they get a copy with the bug in it
        tmp = Path(tempfile.mkdtemp(prefix="vp-bug-"))
        for d in ("pipeline", "selftape", "tests"):
            shutil.copytree(HERE.parents[1] / d, tmp / d, ignore=shutil.ignore_patterns("__pycache__", "family", "models", "venv", "vlo-runtime"))
        if bug:
            put_back(tmp, name)
        tool = os.environ.get("VP_PIPE_PY", r"C:\HomeActingStudio\tools\eval-venv\Scripts\python.exe") if test == "test_casting_copies.py" else sys.executable      # the pipeline's own Python
        cmd, env = [tool, "-B", "-m", "unittest", "tests/" + test], {}
    else:
        cmd = [sys.executable, "-B", str(HERE / test), *parts] if test.endswith(".py") else [sys.executable, "-B", str(HERE / "box.py"), "--run", "node", str(HERE / test), *parts]
    t = time.time()
    try:
        r = subprocess.run(cmd, cwd=tmp or HERE.parents[1], env={**os.environ, "PYTHONIOENCODING": "utf-8", "VP_BUG": name if bug else "", **env}, capture_output=True, text=True, encoding="utf8", errors="replace", timeout=300)
        out = r.stdout + r.stderr
        fails = [l for l in out.splitlines() if l.startswith("FAIL")]
        ran = any(l.startswith(("PASS", "ALL PASS")) or l.endswith(" FAILED") or l.startswith("Ran ") for l in out.splitlines())      # a copy that didn't even start proves nothing
        seen = [l for l in fails if re.search(sign, l)]
        caught = bool(seen) and ran
        why = (seen or fails)[0][:170] if fails else (out.strip().splitlines() or ["no answer"])[-1][:170]
        done = any(l.startswith("ALL PASS") or l.endswith(" FAILED") or l.startswith("Ran ") for l in out.splitlines())
        if bug and not caught:      # passing with the bug in place and never getting there are two different things
            log = Path(tempfile.gettempdir()) / f"vp-bug-{name}.log"
            log.write_text(out, encoding="utf8")
            why = ("the test finished and did not notice. " if done else f"the test did not get to its end (exit {r.returncode}), so this proves nothing. ") + f"Log: {log}\n        " + why
    except subprocess.TimeoutExpired:
        caught, why = False, "took longer than 5 minutes"
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    if not bug:
        good = r.returncode == 0 and ran and not fails if why != "took longer than 5 minutes" else False
        print(("PASS fine without a bug " if good else "FAIL WITHOUT A BUG ") + " ".join([test, *parts]) + f"  ({time.time() - t:.0f} s)" + ("" if good else "\n        " + why), flush=True)
        return good
    print(("PASS caught    " if caught else "FAIL NOT CAUGHT") + f" {name:<18} {what}  ({time.time() - t:.0f} s)\n        {why}", flush=True)
    return caught


if __name__ == "__main__":
    args = sys.argv[1:]
    n = int(args.pop(args.index("--together") + 1)) if "--together" in args else 4
    names = [a for a in args if a != "--together"] or list(BUGS)
    with cf.ThreadPoolExecutor(n) as ex:
        plain = {(BUGS[b][3], tuple(sorted(BUGS[b][4].items()))): b for b in names}                    # each check once
        ok = list(ex.map(lambda b: check(b, False), plain.values())) + list(ex.map(check, names))
    print("ALL PASS" if all(ok) else f"{ok.count(False)} FAILED")
    sys.exit(not all(ok))
