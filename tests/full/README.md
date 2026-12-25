# Full automatic check

`python tests/full/run.py --phone --old` runs everything. Leave a flag out to skip that part.

| Part | What it covers |
|---|---|
| `box.py` | A disposable Studio in a temp folder with made-up scenes, takes, cartoons and edits. Every part below gets its own. |
| `api_checks.py` | Every address of the Studio, bad input, cut-off and stalled uploads, 60 requests at once |
| `screens.cjs` + `scan.js` | 24 screens (every step of a scene and every tab of Studio Edit is one) at 7 sizes: sideways scrolling, cut-off text, covered or tiny buttons, rows out of line, errors |
| `book.cjs` | The Prompt Book layout: tabs, steps, the marked-up script, notes, hidden lines and unsaved work, on laptop, tablet and phone |
| `rehearse.cjs` | Line!, Next, Back and Stop while a scene runs, by mouse, keys and finger: which line it is on, and what can be read |
| `looks.cjs` + `faint.cjs` | All 36 looks on 12 pages at laptop, tablet and phone size, with a job running and one waiting: every word can be read, nothing is too wide |
| `flows.cjs` | 12 jobs done only with what is on screen, at laptop and desktop size, plus keyboard only and no connection |
| `phone.cjs` | The same screens and main jobs by touch on a real phone over USB, with the connection cut and restored, the phone's own keyboard and lists, held sideways, and its real microphone |
| `kept.cjs` | Nothing recorded is lost without a word: the browser closes in a rehearsal, the Wi-Fi goes at the end or falls quiet while a take is sent, a monologue ends with Stop, the device has no room |

Needs: `NODE_PATH` (a `node_modules` with Playwright), `VP_VLO_RUNTIME` (a copy of the timeline build), `ADB` for the phone
(awake, unlocked, USB debugging on). `VP_SHOTS=folder` keeps screenshots.

Cartoons from nothing have their own walks, each on a disposable Studio from `tests/cartoon_studio.py`. `run.py` runs all but
`cartoon_real.cjs` through `walk.py` when `VP_TEST_CAST` is set:
`tests/cartoon_walk.cjs` uses a stand-in painter and helper (about 2 minutes). `tests/cartoon_real.cjs` fakes nothing.

`tests/cartoon_flow.cjs` (same, about a minute) covers faces and poses chosen from a script, pictures used in other shots,
swapping a character, skipped steps, both ways to make the film, the Dad's Laptop notice and Clear all finished.

`tests/places_walk.cjs` (same, under a minute) manages 40 places: find, rename, favorite, put away, delete with a warning.

`tests/script_walk.cjs` (same disposable Studio, under a minute) puts `tests/sample_script.txt`, a script with a title page and names
that aren't in the Library, through the import window, the storyboard's script box and Act.

`tests/full/journeys.py` (about 2 minutes, part of `run.py` when `VP_TEST_CAST` is set) looks for the mistakes the walks above
missed, because they used finished characters, one job at a time and pages that nothing arrived on:

| Part | What it does |
|---|---|
| `cast` | A character with only a picture, from the warning in the import window to acting in a drawn cartoon, and one that fails |
| `voices` | Whose voice each line has (the stand-in's recordings say so), another voice for one cartoon, new ones arriving on an open page |
| `shots` | Keep a pasted script; delete, undo, bring back, cut, join and rebuild shots; change a line while the voices are being made |
| `jobs` | Five jobs on two computers: a line and a moving bar for each, on every page |
| `table` | 36 mixes of character, voice and place: every refusal must say how to get past it, and page and studio must agree |
| `reasons` | Every page at two sizes: a control that can't be used has its reason in sight, nothing is too wide, no odd words |

`journeys.py PART --shots FOLDER` runs one and keeps pictures. A new kind of character, voice or job belongs in `table`.

`tests/full/known.cjs` (about 90 seconds, always part of `run.py`) checks what comes out, not only that something does. Every
check is written down first, as a known input and the expected result. Then it goes through the page in the order a person works:
enter it, compare the screen with the input, submit, look at the result, compare that with the expected result. Sounds are listened
to and pictures are read (`senses.py`, all on this computer). A new feature gets a `check()` here: "it saved" is not a result.

| Group | Known input, and what has to come out |
|---|---|
| `act` | A script: the same text, order, parts and reader's words. A recording with three wrong words: exactly those three |
| `takes` | A take with known words and length: lines matched, casting copy, the same take in Studio Edit |
| `cartoons` | A script with feelings: words, speakers, feelings, preview, a line recorded through the microphone, a copy |
| `library` | A red picture, a drawing, a recording: the same picture, words, size and voice wherever they are offered |
| `edit` | A red clip at 300 Hz and a blue one at 900 Hz: length, colors, pitch and title at given moments of the finished video |
| `projects` `learn` `home` | Every field, note and link: the same after a reload, and links open the thing that was picked |

## The same tests, under other conditions

Most bugs people met were in features that had a passing test. The test was too kind: nothing arrived in between, every answer came
at once, one person used one page, and the test pressed things no hand could reach. These settings work with every `.cjs` part.

| Setting | What changes |
|---|---|
| `VP_HANDS=mouse` or `touch` | Real mouse moves and presses, or fingers; every letter is a key; menus are chosen from with the keys (`hands.cjs`). The scripted runs stay: they are quicker and find other things |
| `VP_WEATHER=busy` | Something new arrives in the Studio every two seconds, so every page redraws all the time |
| `VP_WEATHER=slow` | Every answer takes up to 1.5 seconds |
| `VP_EMPTY=1` | A Studio with nothing in it yet |
| `VP_TEST_PIN=2468` | Behind a (made-up) PIN |

## What can people do on each device?

`python tests/full/things.py` (about 5 minutes, part of `run.py`; `--phone` adds the real phone) asks two questions: **what can people do
on each device**, and **can they do it from start to end and get what they expected before they started?**

- `things.cjs` is the list of jobs. `expect` is written before the first press. The person (`person.cjs`) starts at the front page, goes
  through the menu, finds things by the words on them, and can't press what is folded, covered or switched off. Then they come back
  later and look where they would look: on the page, in the file, in the sound.
- Every job runs on a laptop (mouse and keys), a tablet and a phone (fingers), with `galaxy` on the real phone. `handover` starts on
  one device and ends on another.
- `things.md` puts the devices side by side: each job, what was expected, and yes or no.
- Then every control on every page has to be used by a job, be named by another test, or stand in `things_reviewed.txt` with a reason.
  **A new button that is in none of these fails.** Give it a job first. A line in the reviewed list says who looks at the result, or
  that nobody does.

One job, one device: `VP_THING="slow a clip" VP_THINGS_OUT=folder python tests/full/box.py --run node tests/full/things.cjs phone edit`.
Watch the test itself: two clips of the same video can't show which one came first, and "Me" is also in "Rename".

## What people do

| `people.cjs` | |
|---|---|
| `devices` `restart` `twice` | The same item on two devices, the Studio gone for some seconds, impatient double clicks |
| `leave` `early` `late` `typing` | Press **every** button and leave at once, to Home or to another item of the same kind; type before a page is filled, while late answers land, and while it redraws |
| `mixed` | One change, then one of another kind: after a title, a new name or a volume, the timeline still takes a trim |
| `mic` | The microphone gives nothing: said plainly, nothing empty is sent or offered |
| `windows` | A window that has to wait for an answer: not on top of another one she opened meanwhile, and Esc closes it |
| `next` | From one box straight into the next, everywhere: what she types there lands there, and a button pressed right after typing works |
| `notices` | What is said about jobs, and that nothing on the page stays under the notice |
| `odd` `press` `first` | Emoji, code and endless names; anything pressed in an unplanned order (`VP_LUCK` picks another one); the first day |

`signin.cjs`: the PIN page, a forged cookie, and a sign-in that runs out in the middle of a sentence.

## A pass has to be true

- Never weaken a check, delete a failing test, fake away something broken or swallow an error to get a pass. A pass counts only if the
  Studio really does what the person expects.
- One press has to do. Read what is on the screen, not what is hidden in the page. An error the test sees is an error until its cause is fixed.
- A part that fails and then passes alone is **not a clean pass**: `run.py` says so and ends as failed. Find out why it failed first.
- What stands in for the real thing has to be named with the result: a made-up microphone sound, files given without the phone's own
  picker (`person.cjs` on the real phone), no renderer. `phone.cjs` covers the phone's keyboard, lists and real microphone.

## Does the suite still notice?

`python tests/full/bugs.py` (about 20 minutes) puts each bug people have met back into a disposable copy and checks that the test meant
for it fails. **Every new bug gets a line there first, then its test, then its fix.** If the test doesn't notice the bug, the test is
wrong. Then ask what the bug has in common with older ones, and look for the same pattern in the rest of the app.

## When the computer is slow

Two heavy parts at once, or a locked screen, can make a page take 20 seconds. That looks like a missing button. So
`run.py` leaves the heaviest parts for the end, by themselves.
A part that fails is run once more alone; if it passes then, it is listed as `slow`, never hidden.

## The timeline

`timeline`, `timeline-laptop` and `timeline-effects` (always part of `run.py` when `VP_VLO_RUNTIME` is set) run Studio Edit's own suites:
trims by mouse and finger, the laptop layout down to 1067 x 555 with jobs waiting, the keys and the effects.

Not covered: the Family Desktop's own renderer and natural reader voices as they are installed there, taking a video with the phone's
camera (the file it makes is covered), iPhone and Safari.
