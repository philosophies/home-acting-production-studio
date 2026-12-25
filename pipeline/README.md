Turns a performance video into a reusable **performance asset**, then uses
that asset for a **background swap** or a **character swap**. Jobs run on the ROG or the Ryzen (see *Which machine runs what*). Footage stays on the home network and never
goes to a cloud service.

```
 TikTok / phone video
        │  prep: find the real picture inside the letterbox, crop off caption + watermark bars, cut 5 s segments
        ▼
 take/source/take.mp4 + seg000..N.mp4
        │  asset (vp_01): RealESRGAN 2x → BiRefNet matte × SAM3 person track
        ▼
 take/asset/  plate_2x.mp4 · matte.mp4 · performance_alpha.mov · greenscreen.mp4 · stills/*.png · manifest
        ├── bgswap (vp_02 generates the set, vp_03 composites) ──► take/bgswap/<take>_<bg>.mp4
        └── swap   (vp_04 SCAIL-2 replace mode, 81-frame chunks)  ──► take/swap/<take>_<ref>.mp4 (+ _crop vertical)
```

## Blender sets for background swaps (`vp.py set`)

A set is a Python script in `sets\` that Blender runs headless (no AI model). It renders straight into
`backgrounds\`, so `bgswap` uses it like any other background.

```powershell
& $py vp.py set --name bedroom --take test10                     # day light -> backgrounds\bedroom.png (~40 s)
& $py vp.py set --name bedroom --take test10 --light evening     # -> backgrounds\bedroom_evening.png
& $py vp.py bgswap --take test10 --background bedroom
```

- **Same room every time.** The script fixes the room, so every take of a piece gets an identical set. `--seed`
  only reshuffles the books and plants.
- **Match the phone, not the other way round.** `--cam-height` (default 1.25 m), `--focal` (26 mm equivalent),
  `--tilt`, `--focus` (where she stands, 1 m) and `--fstop` (background blur) should match how the take was shot.
  Match the light too: use `day` for her usual flat, cool front light. `evening` only works if she is lit warm.
- **Editing a set:** ask Claude to change `sets\<name>.py` ("move the bookshelf left", "make the walls sage"). You can
  also open `sets\renders\<name>.blend` in Blender to look around. Shared helpers are in `sets\_setlib.py`.
- **Realism comes from real assets.** Floors, fabrics, the view outside the window (an HDRI) and props are CC0
  downloads from Poly Haven in `sets\assets\polyhaven\`. `sources.json` there records each one's source, authors
  and license. To add more, run `python sets\fetch_assets.py --dry-run id:1k ...` to see sizes, then run it again
  without `--dry-run`. Wall art is made locally with Z-Image (`sets\assets\art\`) and placed in the frames.
- **In set scripts:**
  - Use `S.pbr(..., recolor=True, tint=...)` to recolour a fabric. Poly Haven fabrics come pre-coloured.
  - Use `S.model()` to place a prop at real size.
  - Use `S.swap_image()` to put our own art in a frame.
  - Use `S.drape()` to drop cloth (simulated) onto furniture. It works for a duvet but crumples small throws, so
    model those folded.
- **Exposure:** the bedroom uses `--exposure -0.4`.
- Blender 5.2 is at `C:\Program Files\Blender Foundation\Blender 5.2` (override with `VP_BLENDER`). It renders with
  OptiX on the 4080.

## Which machine runs what (ROG vs Ryzen)

**Rule:** the Ryzen runs every job it can finish in under 30 minutes. The ROG only gets jobs that would take longer
there, or that the Ryzen can't run at all. Each command decides when it starts and prints its choice, for example
`vp 01 asset segment x12: ROG (about 120 min on the Ryzen, over the 30 min limit)`.

| Job | Runs on | Why |
|---|---|---|
| `vp.py set` (Blender sets) | Ryzen | about 75 s (measured) |
| `vp.py bgswap` (vp_03) | Ryzen | 17 s per 5 s segment (measured), output identical to the ROG's |
| `vp.py background` / `ref`, `animate.py art`, Library pictures (vp_02 Z-Image) | Ryzen | 15 s with the same description, ~38 s with a new one (measured 2026-12-14, models on the C: SSD) |
| `vp.py asset` (vp_01 RealESRGAN + BiRefNet + SAM3) | Ryzen if under 30 min (takes up to about 40 s of footage), else ROG | ~3.5 min per 5 s segment (measured); matte matches the ROG's (IoU 0.999) |
| `vp.py swap`, `tools\face_pass.py` (vp_04 SCAIL-2 14B) | ROG | the 14B model needs more than the Ryzen's 8 GB VRAM + 16 GB RAM |
| `animate.py render` (vp_05 InfiniteTalk 14B) | ROG | same |
| Designed voices (Qwen3 VoiceDesign: `voice_design`, `animate.py voices`) | ROG | too slow on the 2070 Super |
| Reader voices (Kokoro + Qwen3 CustomVoice), line check (faster-whisper), describe helper, `actor.py` card/export/prep | Ryzen | run by the studio itself; the Python environments are on the Ryzen since 2026-12-13 |
| `ingest.py` batches | either | command line only, run where the footage is |

- **Lighter models on the Ryzen:** Z-Image runs there as `z_image_turbo_int8_convrot` with the `qwen_3_4b_fp8_mixed`
  text encoder. The full-precision files (12.3 GB + 8 GB) don't fit its 16 GB RAM plus page file. The second load
  failed with "paging file is too small". The quality is the same, but a given seed gives a different picture on
  each machine. To reproduce an older ROG-made image exactly, run with `$env:VP_ON = "rog"`. The swap list is
  `RYZEN_MODEL_SWAP` in vp.py.
- **The Ryzen's models live on its C: SSD** (since 2026-12-14): the 7 model files it uses are in
  `C:\HomeActingStudio-fast\`, with links at their old places under `D:\HomeActingStudio`, so no path changed. See
  *Ryzen speed* below.
- **ComfyUI on the Ryzen** is started by the worker itself, listening on 127.0.0.1 (and on its home address for the
  ROG only, once `Open-ComfyForROG.ps1` has been run), with ComfyUI's default dynamic VRAM and
  `--disable-pinned-memory` (otherwise ComfyUI locks 6.5 GB of the 16 GB RAM) and `--fast-disk` (weights load
  straight from the model files on the C: SSD instead of passing through RAM; ComfyUI only does that by itself on
  NVMe drives). Start-up takes ~20 s. Start-StudioComfy.ps1 used to add `--lowvram --disable-dynamic-vram` for
  the "Server" role; that put BiRefNet on the CPU (~14 s per frame; a 5 s asset segment ran past 40 min) and slowed
  Z-Image to ~2 min. Those flags were removed on 2026-12-10, so a hand-started ComfyUI on the Ryzen is fast too.
- **Estimates** come from measured Ryzen times in `ryzen\rates.json`. Every Ryzen job updates them.
- **Override:** set `$env:VP_ON = "rog"` or `"ryzen"` before a command. `vp.py ryzen` shows the worker's state.
- **If the Ryzen worker is off,** everything runs on the ROG. If it is busy, jobs queue there in order.
- **How it works:**
  - The ROG copies a job's inputs into the Ryzen's ComfyUI `input` folder over the D share. It drops the graph in
    `D:\HomeActingStudio\render-queue\jobs`.
  - The worker (`Start-RenderWorker.ps1`, started at logon) starts the Ryzen's ComfyUI with its own launcher if
    needed, and runs the job there locally. No network port is opened.
  - The ROG copies the results back, then deletes that run's inputs and outputs from the Ryzen. Her footage doesn't
    pile up on its shared drive.
  - ComfyUI's models are unloaded before Blender renders, and ComfyUI is stopped after 20 idle minutes.
- **Updating the worker:** copy `ryzen\Start-RenderWorker.ps1` to `\\STUDIO-HOST\D\HomeActingStudio\`. The
  running worker notices the change and restarts itself between jobs.
- **One-time Ryzen setup:** install Blender 5.x. Then, as the normal user, run
  `powershell -ExecutionPolicy Bypass -File D:\HomeActingStudio\Install-RenderWorker.ps1`.

## Home is the Ryzen: the studio page starts jobs (`studio_jobs.py`)

Her projects and these scripts now live on the Ryzen in `D:\HomeActingStudio\pipeline`. That covers takes,
cartoon projects, the actor kit, backgrounds, refs, the voice bank and cast. The ROG's copy in
`C:\HomeActingStudio\pipeline` is a backup plus the code its puller runs. Keep both copies of the `.py` files the
same.

The Self-Tape Studio page (app.py on the Ryzen) starts jobs through `studio_jobs.py`:
- **Light jobs run on the Ryzen, one at a time:**
  - take check (`actor.py check`)
  - put me in a set (asset + background swap)
  - background swap
  - Blender set
  - new cartoon project
  - finishing (stitching) a cartoon
- **Heavy jobs go to the ROG queue:** cartoon renders, voices, character swaps, and assets for takes too long for the Ryzen (over 30 min).
  - A take that is too long is prepared on the ROG first. Its background swap waits on the Ryzen until the results come home.
  - The studio brings finished ROG jobs home every minute.
- **Allowed jobs only.** Only the kinds listed in `studio_jobs.LOCAL` and `rogqueue.KINDS` run, and their names and options are checked twice: once when submitted, and again when the job is picked up.
- **Job files** live in `D:\HomeActingStudio\studio-jobs\{waiting,running,done,failed}` as JSON, with logs in `studio-jobs\logs`.
- **The render worker is restarted if it stops.** Before any job that needs the Ryzen render worker, the studio checks its heartbeat. It also checks once a minute, and if the heartbeat has stopped it runs the worker's sign-in task ("Studio Render Worker").
- **The studio restarts itself** when `selftape\app.py`, `studio_jobs.py` or `rogqueue.py` change. It waits until no job or voice preparation is running first.
- **The page can play her files.** `/media/<path>` streams files from takes, animate, backgrounds, actors, refs and cast to signed-in devices, with byte ranges so phones can seek.

**Takes from the phone (2026-12-13).** The page's Takes place handles takes from the phone:
- It stores each take untouched as `actors\performer\takes\YYYY-MM-DD_<scene>_takeN.<ext>`.
- It hears it once: the line check runs inside the studio and writes `analysis\<take>.transcript.json`, so actor.py doesn't transcribe again.
- It then runs `actor.py card` (giving `analysis\<take>.card.json` and `stills\<take>.jpg`).
- **Casting copy** runs `actor.py export`: trim to the performance plus one volume change (aim -16 LUFS, peaks at or below -1.5 dB), giving `actors\performer\casting\Name_Role_Scene.mp4`. The name comes from `selftape\studio.json` (`casting_name`).
- **Put me in a set** on a library take runs `actor.py prep`, which makes `takes\<take>` cut to the performance. It then submits put_in_set, which picks the Ryzen or the ROG as usual.
- `vp.py prep` now scales 4K down to 1080p.

From the command line, on the Ryzen:
```powershell
$py = "D:\HomeActingStudio\tools\eval-venv\Scripts\python.exe"
& $py studio_jobs.py submit put_in_set --take test10 --background palace
& $py studio_jobs.py list
```

Paths are now relative to the folder above `pipeline`. vp.py's `ROOT` is `C:\HomeActingStudio` on the ROG and
`D:\HomeActingStudio` on the Ryzen. ComfyUI, the face models, the selftape and tts environments, and the Whisper
model are all found from there. `VP_ROOT` overrides it.

## Her library (`library.py`)

The studio page's Library runs these as jobs (studio_jobs kinds character_make, character_finish, background_make,
place_shot on the Ryzen; rogqueue kind voice_design on the ROG, which has the VoiceDesign model):
```
& $py library.py character buddy --look "a chubby orange cat ..."     # 3 designs -> cast\mine\buddy\rounds\NNN\
& $py library.py character buddy --mode like --from 2-3                # 3 close variations of round 2, design 3 (img2img)
& $py library.py character buddy --mode picture                        # her cast\mine\buddy\picture.png in studio style
& $py library.py character-finish buddy --pick 2-3                     # cut-out + bust (or from her own model_full.png)
& $py library.py background moon_kitchen --look "..." --for cartoon    # cast\backgrounds\ (tall) | --for set: backgrounds\ (wide)
& $py library.py shot PROJECT --image s01.png --who performer,buddy --bg moon_kitchen [--shot bust]
& $py library.py voice space_captain --describe "..."                  # ROG: voicebank\_choices\NAME_1-3.wav
```
Her characters use the family's STYLE minus the family's colours (so the colours she asks for win), are listed in `cast\mine\cast.json`, and `place.py` reads them alongside
the family (family names can't be reused). Things she made carry `"by": "performer"` in their .json and are the only ones
she can delete. Deleted characters go to `pipeline\_deleted\`.
Queue controls: `studio_jobs` retry/dismiss/Runner.stop_job, `rogqueue` request_stop (a `stop` file the puller
checks every 5 s) and dismiss. The puller restarts itself when `rog_puller.py` or `rogqueue.py` changes.

**Describe helper:** the studio page's "Help me describe it" rewrites her words into drawable ones with
Qwen3-4B-Instruct-2507 (Q4_K_M GGUF, from unsloth on Hugging Face) run by llama.cpp's `llama-server` (Windows CPU
build b13171) from `tools\llama\` and `models\llm\` under the studio root. The studio starts it on demand on
127.0.0.1:8660 (loopback only), on the CPU so it doesn't compete with ComfyUI, and stops it after 10 quiet minutes.
The studio waits up to 180 s for an answer. Studio jobs (and the ffmpeg they start) and Blender renders run at
below-normal priority, so the helper, the reader and the line check get the processor first when the Ryzen is busy.
Backgrounds painted again keep the previous picture in `_earlier\` next to them.

## Ryzen speed (stress test and fixes, 2026-12-14)

The Ryzen (16 GB RAM, models on a hard disk) ran out of memory when pictures, cut-outs and the studio's helpers ran
together: free RAM fell to 7 MB and the model files were read back from D: at about 2 MB/s. Graphics card, processor
and temperatures were fine. Three fixes:

1. `--disable-pinned-memory` for the Ryzen's ComfyUI (in `Start-RenderWorker.ps1` and `Start-StudioComfy.ps1`).
2. `D:\HomeActingStudio\Move-RyzenModels.ps1` (run once as administrator on the Ryzen) copied the models the Ryzen
   uses to `C:\HomeActingStudio-fast\`, checked every byte, and left links at the old D: paths. The originals are kept
   in `D:\HomeActingStudio\_moved-to-C\` until deleted. `Move-RyzenModels.ps1 -Undo` puts everything back.
   **If you add a model the Ryzen uses,** put it on D: as usual; it works, but with `--fast-disk` (December 18) it is
   read from the hard disk while it runs, which is slow. Add it to the script's list and run it again as
   administrator to move it too (it skips what's already moved).
3. Background jobs at below-normal priority, and a 180 s wait for the describe helper (see *Her library*).

| Measured on the Ryzen | Before | After |
|---|---|---|
| Picture, new description | 79-92 s | 37-38 s |
| Picture, same description | 20-24 s | 15 s |
| Cut-out | 9.6 s | 1.8 s |
| Free RAM with everything running | 7 MB | 1.4-2.6 GB |

**Stress test:** `D:\HomeActingStudio\Test-RyzenStudio.ps1` (administrator PowerShell on the Ryzen, studio idle,
about 25 min). It runs library-style pictures, cut-outs, the reader, line check, describe helper, natural voices and a
video encode, alone and together, logs the graphics card, memory and disks every 2 s, cleans up after itself and
writes `Logs\stress-<time>\summary.txt`. It changes no settings. `-Quick` is a 5-minute version.
A RAM upgrade (2x16 GB DDR4-3200 in the two free slots, then XMP on) is optional now.

## The Ryzen's ComfyUI page from the ROG

The render worker starts ComfyUI on the Ryzen when a job needs it and stops it after 20 idle minutes. ComfyUI has no
password, so it listens on the Ryzen only, unless `D:\HomeActingStudio\Open-ComfyForROG.ps1` has been run once as
administrator there. That script lets only the ROG (192.0.2.20) connect to port 8188 and blocks everyone else
(undo with `-Remove`). It also writes `comfy-lan.json`, after which the worker listens on 192.0.2.10 too.
On the ROG, `pipeline\Open-RyzenComfy.cmd` drops a `gui` job into `render-queue\jobs` to start ComfyUI if it's off,
waits for it, and opens http://192.0.2.10:8188. The worker doesn't idle-stop ComfyUI while that page is open.
GUI prompts and studio jobs share the one ComfyUI queue and the 8 GB card. The worker starts ComfyUI with
`--disable-all-custom-nodes`, so custom nodes aren't available there.

## Heavy jobs wait for the ROG (`rogqueue.py`, `rog_puller.py`)

The Ryzen is always on; the ROG comes and goes and accepts no connections. So jobs only the ROG can run wait in a
queue on the Ryzen (`D:\HomeActingStudio\rog-queue`), and the ROG **pulls** them when it's free. Free means:
**plugged in, untouched for 10 minutes, and nothing full-screen running**.

```powershell
& $py rogqueue.py submit animate_render --project xmas_ep1          # render + stitch (add --shot 3 --force for one shot)
& $py rogqueue.py submit animate_voices --project xmas_ep1          # art + voices + lines
& $py rogqueue.py submit animate_make   --project xmas_ep1          # all of it: art, voices, lines, render, stitch
& $py rogqueue.py submit swap  --take test10 --ref raincoat --prompt "..."
& $py rogqueue.py submit asset --take hallway_3B-7
& $py rogqueue.py list                                              # what's waiting, and what the ROG is doing
& $py rogqueue.py collect                                           # copy finished results into this machine's projects
& $py rogqueue.py retry ID   /   cancel ID
& $py rogqueue.py run-now [--jobs N]   /   run-now --end               # start now instead of after 10 idle minutes
```

- **Submitting** copies the job's inputs into the queue, without `work\` folders, alpha .mov files or old results,
  and estimates the ROG time.
- **The puller** (`rog_puller.py`, sign-in task "Home Acting and Production Studio ROG Puller", no window) does the following:
  - claims the oldest job and caches its inputs in `C:\HomeActingStudio\rog-cache\<id>`
  - starts ComfyUI if none is running, and runs the job with `VP_DATA` pointed at the cache, so it never touches
    the ROG's own projects
  - copies every changed file back to the job's `out\` folder, then deletes the cache
- **When someone uses the ROG** (or unplugs it), the job pauses before its next chunk (5 min at most). The ComfyUI
  the puller started is stopped, and the job goes back to the queue. It resumes from its finished chunks after the
  next 10 idle minutes.
  - Tested 2026-12-12: chunk 0 finished, paused, and on resume only chunk 1 ran. The seam is clean.
- **Run now** (`rogqueue.py run-now`, or Run now in What's cooking) writes `rog-queue\run-now.json`
  `{jobs: N or null, done, until}`. While it's on, the puller skips the 10 idle minutes and the full-screen check,
  and input doesn't pause its jobs. The charger still does: on battery it waits. Each job that finishes, fails or
  is stopped counts. The puller deletes the file when the count is reached, the queue is empty, or `until` has passed
  (`RUN_NOW_HOURS` = 8). It shows a notification when a Run now starts and ends. Tested 2026-12-14 in a sandbox queue
  with `--idle-file` and `--power-file`.
- **`--force`** is applied once, when the job's cache is built: the old shot files are removed. Resumed jobs never
  see the flag.
- **Only known job kinds run,** with plain names and allowlisted options. A tampered job file is rejected and lands
  in `failed\`.
- **Notifications:**
  - Windows toasts on the ROG: at sign-in or return while work waits, every 2 h while it keeps waiting, and when a
    job pauses, finishes or fails.
  - The Self-Tape Studio page shows a "Waiting for the ROG" strip (amber after 24 h), and the ROG's state, from
    `/api/queue`.
- **Results:** jobs the ROG submitted itself are collected automatically. Others need `collect` on the machine that
  asked (the Ryzen-hosted studio will do this itself).
- **Logs:** `C:\HomeActingStudio\Logs\rog-puller.log`; each job's own log is in its queue folder.
- **Install / remove:** `powershell -ExecutionPolicy Bypass -File Install-RogPuller.ps1 [-Remove]` (no admin).
- **Bedroom-friendly:** the puller never keeps the *screen* on. The screen turns off on its normal timeout.
  - While work is waiting or running on AC, the puller asks Windows to keep the *system* out of standby
    (`powercfg /requests` shows it under SYSTEM and EXECUTION). This laptop uses Modern Standby, and goes into standby
    when the screen times out otherwise.
  - Notifications are held while nobody is at the ROG, and shown together when someone is back.
  - Any standby that still happens is logged ("the ROG was in standby for about N min").
- **If the ROG sleeps** soon after it's left idle, or when the lid closes, it only gets a short window to work. Set
  "when plugged in" sleep to 1 h or never, and lid close to "do nothing", for overnight runs.

## Camera / phone footage: ingest → batch → stitch (`ingest.py`)

Use this for real recordings: phone originals, camera cards, a folder of takes plus separate sound. `vp.py prep`
is only for social-media downloads.

```powershell
$py = "C:\HomeActingStudio\tools\eval-venv\Scripts\python.exe"
& $py ingest.py ingest --input "D:\shoot_2026-12-10" --project hallway       # analyse + organise (CPU, ~5 min per 8 takes)
#   -> open projects\hallway\review.html, edit projects\hallway\clips.csv if needed (order, in/out, status=skip)
& $py ingest.py batch  --project hallway --do bgswap --background palace      # or --do asset / --do swap --ref ... --prompt ...
& $py ingest.py stitch --project hallway --variant bg:palace                  # or original / swap:NAME / greenscreen
```

**What ingest does**
- **Checks every file** for frame rate, *variable* frame rate (phones slow down in low light), HDR, rotation,
  baked-in black bars, audio presence and loudness (clipping, too quiet).
- **Conforms** each file into `masters\` (constant frame rate, standard colour, rotation applied) and `audio\` (WAV).
  Everything downstream counts frames on these masters, so cuts and audio always line up.
- **Finds the takes:**
  - Uses the slate call ("mark it"), the clap, "action" and "cut".
  - Long recordings without slates are split at pauses (`--gap`, default 4 s).
  - The in-point is 2 s after the clap, which clears the slate.
  - Names come from camera-report file names (`3B-7` = scene 3, shot B, take 7).
- **Separate sound files:** if a file has no speech, it's labelled room tone. If it has speech, it's synced to the
  camera take whose waveform matches. It is never attached by guesswork.
- **Measures faces and people** per take. Takes with nobody in them (inserts, props) are passed through untouched by
  `batch`.
- **Writes** `clips.csv` (edit it) and `review.html` (three frames per take, the dialogue, warnings).

**Stitch** rebuilds the whole piece in `clips.csv` order:
- Processed takes are used where they exist and the original footage everywhere else, so a half-finished batch
  still gives a complete cut.
- Audio is cut from the masters at the same frame numbers as the picture, so sync can't drift.
- Black bars are put back.
- It also writes a CMX3600 `.edl` you can import into Resolve or Premiere.
- `--logo FILE` adds an end card, which is required for EditStock practice footage you post.

**Which takes suit a background swap:** wide and medium shots where each person's head is in frame. In tight
coverage where only a torso, back or hands are visible (over-the-shoulder inserts), the person detector doesn't
recognise a person, so those parts drop out of the matte. Set those takes to `status=skip`, and stitch uses the
original footage for them.

**Recording settings for the Phone (Camera › Settings › Video):**
- Turn **Auto FPS off**. This is what causes variable frame rate.
- Turn **HDR10+ video off**.
- Use 30 fps (or 24) and 4K or 1080p.
- Use Pro Video mode if you want locked exposure.
- For a long recording with several takes: clap once and say "take two", then wait a beat before starting. The
  clap and the spoken take number let ingest split the file and label the takes.

**Eyeglass reflections are fixed at the shoot, not in post.**
- I tested removing them with pixel math, which can't distort anything. It barely reduced window sheen, couldn't
  touch reflections over the iris, and left a blue tint where it did work.
- Models that remove reflections in post re-draw the eye (or remove the glasses entirely), which is the distortion
  to avoid.
- What works, in order of ease:
  1. Tilt the glasses down slightly: lift the arms about 1 cm above the ears.
  2. Move the ring light or key light higher and off to the side, at least 30–45° from the lens.
  3. Use frames with anti-reflective lenses, or empty prop frames, for performances.
  4. Use a clip-on polarising filter on the phone for window reflections.

## Animated shorts from drawings: voices + lip-sync (`animate.py`)

Turns 2D art (drawings, paintings, Z-Image frames) into a talking cartoon short: characters get generated
voices (Qwen3-TTS, in `C:\HomeActingStudio\tts\venv`) and their mouths are animated from the voice track
(InfiniteTalk, built into ComfyUI). Everything runs locally.

```
python animate.py new    myshort     # creates animate\myshort\ with a starter script.txt
#   edit script.txt, put drawings in animate\myshort\art\
python animate.py art    myshort     # Z-Image any missing shot image that has  draw: <prompt>
python animate.py voices myshort     # one voice per character -> voices\NAME.wav (+ _2, _3 to choose from)
python animate.py lines  myshort     # every line in its character's voice -> lines\001.wav ...
python animate.py render myshort     # lip-synced video per shot -> shots\shot_01.mp4 ... (resumable)
python animate.py stitch myshort     # 1080x1920 short with captions (+ music.mp3 if present) -> myshort_final.mp4
python animate.py all    myshort     # all of the above
```

**Easiest way:** double-click `Animate.cmd` in this folder. Option 1 makes a project folder with a HOW-TO; you
add drawings to `art\` and write `script.txt` (plus any recordings in `lines\` as 001.m4a, 002.wav ...).
Option 2 makes voices and lines to listen to; option 3 renders and finishes the film.

Script (`animate\<project>\script.txt`):

```
MAVIS  = an elderly woman in her late seventies, warm raspy voice, Southern accent, slow and teasing
HOWARD = an elderly man in his eighties, deep gravelly voice, grumpy and dry

[bench.png | MAVIS left, HOWARD right | prompt: the two old friends sit on the bench and talk]
MAVIS: Howard, I baked you a pie. Say thank you.
HOWARD (grumpy): It's burnt, Mavis.
[mavis.png | MAVIS | draw: 2D cartoon close-up of ... | prompt: she laughs]
MAVIS: Then you'd better eat it fast.
[park.png | 3s | prompt: leaves blow across the path]      <- silent shot, 3 seconds
```

- **Cast with positions** (`left` / `right` / `center`) tells it who is on screen. With two characters only the
  speaker's mouth moves. A custom region is `art\<image>_<NAME>.png` (white = that character).
- **Anyone not in a shot's cast** (or NARRATOR) is heard but not lip-synced: voice-over.
- **Changing a voice**: listen to `voices\NAME*.wav`; copy a candidate over `NAME.wav`/`NAME.txt`, or edit the
  description and run `voices --force`. Then `lines --force` and re-render.
- **Changing one line**: delete `lines\NNN.wav`, run `lines`, delete that shot's `shots\shot_NN.mp4`, `render`.
- **Voice bank (reusing voices across projects)**: `pipeline\voicebank\NAME.wav` + `NAME.txt` (the exact words in
  the clip; transcribed automatically with faster-whisper if missing - check it). In a script, `WIZARD = @old_wizard`
  copies that voice into the project instead of designing one. Save a voice you like with
  `python animate.py keep PROJECT WIZARD --as old_wizard` (Animate.cmd option 5); list them with `animate.py bank`.
  A clip from elsewhere works too if you have the right to clone it: 8-20 s, one speaker, no music, some range.
- **Performer (or anyone) voicing a part**: the studio page's Make place records it as `lines\NNN.mine.wav` (trimmed,
  -18 LUFS); by hand, save `lines\NNN.m4a/.mp3/.flac/.ogg`. Recordings are used as-is and always win over a generated
  `NNN.wav`. A character with no `NAME = ...` line is treated as voiced by a person: `lines` skips their lines.
- **The studio page (Make)** lists `animate\*` projects (`make.json`: title, owner `performer` or `family`, optional
  `show_after` date to keep a surprise hidden), edits script.txt, records her lines, uploads art, swaps voice
  candidates and starts `animate_voices` / `animate_render` (ROG) and `animate_stitch` (here). Script parsing is shared
  in `animate_script.py` (standard library only). A script saved from the page runs `rekey`, which moves line audio
  and shot renders to their new numbers so inserted or removed lines don't put audio on the wrong words;
  anything no longer used goes to `work\_old\`.
  Her cartoons (owner `performer`) are edited as a **storyboard**: the page posts the shots (who's in each, left to
  right; where; framing; movement; lines) to `/api/make/PROJECT/board`, and the studio writes script.txt from it
  (voice lines from the Library, cast names = Library keys in capitals, like place.py's speaker masks) and runs
  `rekey`. New shots get picture names she never sees (`shotN.png`); make.json `board` keeps each shot's place.
  A picture made from characters leaves `art\STEM.made.json` (who, background, framing), so the page can say when
  the picture no longer matches its shot; an older picture is judged by its speaker masks. Her **Make my cartoon**
  button is the ROG kind `animate_make` (art, voices, lines, render, stitch). Family projects keep the text editor.
  Studio rule: real voices are used directly and never cloned into a voice model; only designed voices are cloned.
- **Art that animates well**: a visible mouth, face toward the camera or three-quarters, face not tiny.
  Stick figures, profile-only faces and abstract paintings won't lip-sync convincingly.
- **Shot prompts describe motion, not speech.** Don't write "they talk" in `prompt:` - who speaks is added
  automatically per line, and "talk" makes the listener move their mouth too.
- Each line is rendered as its own segment, continuing from the previous frames, so a shot stays continuous
  while the speaker changes. Generation is 480x832 at 25 fps and upscaled to 1080x1920 at stitch.

## Actor kit: setup check + progress over time (`actor.py`)

One folder per actor: `actors\<name>\takes\` holds her takes, named `YYYY-MM-DD_piece_label.mp4`
(for example `2026-10-08_lighthouse_day3.mp4`). Phone originals are best. TikTok copies work, at lower quality:
`C:\HomeActingStudio\tools\yt-dlp\yt-dlp.exe <url>` downloads one.

```
python actor.py check performer        # about 20 s per take, no GPU needed -> actors\performer\report.html
```

- **Readiness card for each take**: character swap, background swap, driving an animated character, and casting
  self-tape. Each is green, amber or red, with the reason why.
- **Progress table** for each piece (day 1 vs 2 vs 3): line accuracy, pace, pauses, vocal range, volume variety,
  gesture energy, and facing the lens.
- **Fix list for the next recording**: what to change at filming time (screen reflections in glasses, framing,
  mic distance, wall).
- `library.json`: every take with its transcript and readiness, so later jobs can pick the right take.
- Put the real script in `actors\<name>\pieces\<piece>.txt` for true line accuracy. Without it, the fullest take is
  the reference, and speech-to-text slips count against it.

## Why the prep matters for these videos

A downloaded social video can be 576×1024 with the real picture only a 576×320 strip in the middle. A face is then often
under 100 px tall, the point where swaps start to distort faces. Prep crops the strip, and the asset step upscales it 2x.

## Run it

Start ComfyUI first (`Start-StudioComfy.ps1`), then from `C:\HomeActingStudio\pipeline`:

```powershell
$py = "C:\HomeActingStudio\tools\eval-venv\Scripts\python.exe"

# 1. one take -> asset (+ optional background swap in the same run)
& $py vp.py all --video "C:\Users\you\Downloads\Download.mp4" --take monologue1 --bg-prompt "Old lighthouse kitchen, small round window, soft morning daylight, realistic photograph, eye-level camera"

# or step by step
& $py vp.py prep  --video "C:\Users\you\Downloads\Download (1).mp4" --take monologue3   # --start 20 --duration 30 for a section
& $py vp.py asset --take monologue3

# 2. background swap: generate a set or use your own picture
& $py vp.py background --name palace --prompt "Old lighthouse kitchen, small round window, soft morning light, realistic photograph"
& $py vp.py background --name bedroom --image "C:\path\to\photo.jpg"
& $py vp.py bgswap --take monologue3 --background palace            # --harmonize 0..1 tints her toward the set (default 0.15)

# 3. character swap: make or supply a reference, then swap a section
& $py vp.py ref  --name raincoat --prompt "A young actor wearing a long red raincoat and a yellow rain hat"
& $py vp.py swap --take monologue3 --ref raincoat --start 0 --duration 10 --prompt "A young actor ... in a long red raincoat, standing against a plain light grey wall, performing a monologue, soft indoor light, sharp focus."
```

`--ref` takes a name from `refs\` or a path to any image. Steps can be re-run: `asset` skips segments already
done (`--force` redoes them).

## What you get (`takes\<take>\`)

| File | Use |
|---|---|
| `asset\performance_alpha.mov` | ProRes 4444 with transparency + audio. Drop it on a track above any background in Premiere, Resolve, Final Cut or After Effects. |
| `asset\greenscreen.mp4` | The same cut-out on #00B140 green, for phone editors (CapCut etc.) that only have chroma key. |
| `asset\plate_2x.mp4` / `matte.mp4` | The 2x upscaled clean picture and its matte, for compositing by hand. |
| `asset\stills\*.png` | Transparent cut-outs: one every 10 s plus the 3 most frontal, sharp frames (`best_*`), for thumbnails and posters. |
| `manifest.json` | Crop box, fps, frame counts, face size stats, the subject's horizontal range (used for the swap crop). |
| `bgswap\<take>_<bg>.mp4` | Her performance in the new set, original audio. |
| `swap\<take>_<ref>.mp4` | The swapped character pasted back into the full 2x frame. |
| `swap\<take>_<ref>_crop.mp4` | The swapped area alone (portrait-ish crop). |

## The workflows (`workflows\`, ComfyUI API format, can be dragged into ComfyUI)

| File | What it does | Built from |
|---|---|---|
| `vp_01_asset_segment` | RealESRGAN 2x → BiRefNet matte × (SAM3 "person" track, grown 24 px) → plate + matte videos | the A_combined matte test |
| `vp_02_generate_image` | Z-Image Turbo, 8 steps, for sets (1152×640) and character refs (768×1024) | the tested Z-Image graph |
| `vp_03_bgswap_segment` | Background scaled to the plate, light colour harmonize, matte composite | bg_replace |
| `vp_04_swap_chunk` | SCAIL-2 int8 replace mode + DPO + distill LoRA (6 steps, cfg 1); takes the previous chunk for continuity and colour-matches to its last frame | swap_scail2 |

## Timing on the ROG (RTX 4080 Laptop 12 GB)

| Step | Speed | A 100 s take |
|---|---|---|
| asset | ~3.3 min per 5 s segment (upscale + matting) | ~65 min |
| background / ref image | ~25 s | — |
| bgswap | ~10 s per 5 s segment | ~3–4 min |
| swap, square window (default) | ~6.2 min per 81-frame chunk (2.5 s of video) | ~2.2 h |
| swap, `--max-aspect 1.55` (wide gestures) | ~14 min per chunk | ~5 h |

Swap long takes overnight, or pick the best section with `--start/--duration`. Finished chunks are kept in
`work\swap_<name>\`. Re-running the same command resumes and reuses them. Add `--force` after you change the
prompt, ref, seed or window.

## Tips

- **Backgrounds:** these takes are framed waist-up from about chest height. Ask for "eye-level camera" and avoid
  sets whose floor runs up to the middle of the frame, or she looks like she is floating.
- **Character refs:** waist-up or full-body, facing the camera, plain background, arms relaxed. `vp.py ref` adds
  that framing to your prompt automatically. Keep the costume prompt and the swap prompt the same.
- **Swap replaces the whole person, face included.** If the goal is *her* acting in a new place, use the asset +
  background swap and keep her real face. Use swap for characters that aren't her (creatures, a different age,
  a costume double). That follows the studio rule: no face model of her, and casting self-tapes stay unaltered.
- **Swap window:** by default the swap is limited to a square around her (640×640). When her arms go past it,
  a little of her real sleeve can show at the window's soft edge in the full-frame output. Two ways to handle it:
  use the `_crop` file, or re-run with `--max-aspect 1.55`, which covers her whole gesture range on these takes.
  Paste-back matches the re-rendered wall to the original at the window edges, so the window boundary doesn't
  show as a band.
- The TikTok logo sits inside the picture for the first few seconds of each upload. Background swap removes it
  (it is on the wall). The swap crop usually leaves it outside.
