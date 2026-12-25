# Home Acting & Production Studio (Self-Tape Studio)

A scene partner, line checker and project home that run entirely on the home network. Nothing is uploaded anywhere.

## Finding your way
Five areas, as tabs down the right side on a laptop or tablet, and along the bottom on a phone.
- **Studio**: the home page. Pick up what you were last on, see **What's cooking** (jobs working, waiting for Dad’s Laptop, or ready to watch), and your recent scenes.
- **Act**: rehearse and film. It has two parts:
  - **Scenes**: your script library. It's saved on the studio computer, so a scene you add on the laptop is on your phone too. **+ New scene** starts one, and **Import script** brings one in.
  - **Takes**: send a take from your phone, get its check card, make a casting copy, or put yourself in a set.
- **Cartoons**: your cartoon shorts. It has two parts too:
  - **Stories**: every cartoon, shot by shot. Pick who's there and where, write what they say, record your lines, and the studio makes it move.
  - **Library**: characters, backgrounds, pictures and voices.
- **Edit**: Studio Edit. Cut takes and cartoons together, with titles, transitions, green screen, music and sound effects.
- **Learn**: the Academy. Choose a module, try a lesson and use Link studio work to attach a reference to your evidence. Wait for Saved to studio before changing devices. Reload an older tab before editing. All signed-in devices share one record. To bring in offline work, export it from the original guide and import it in Setup & backup. This replaces the shared record. Keep backups private.

Beside the five areas:
- **Projects** (you don't have to use them) keeps the scenes, takes, cartoons and edits for one production together.
- **Activity** goes straight to What's cooking.
- **✦ Look** changes how the Studio looks on this device. There are 36 looks, and it starts with **Prompt Book**, a marked-up script. Tap a star to keep a favorite. **Motion** turns the moving effects on or off. Your work stays the same.

The Studio opens like a book: two pages side by side on a laptop, one above the other on a tablet, one at a time on a phone.

Inside a scene, the script is on one side with your lines highlighted. On the other side are the steps: **Your part** (who you're playing, the voices and the sound check), **Prep** (Scene prep and Beat notes), **Rehearse**, then **Line check** with every run of that scene. On a phone, **Script** is a step too.
- **Scenes save themselves.** That includes the script, the title (tap it to rename), your part and the voices.
- **Delete this scene** is at the bottom of a scene. Deleted scenes go to `selftape\scenes\_deleted`, so a grown-up can bring one back.

## Start it
Double-click **Start Self-Tape Studio.cmd**. A browser tab opens at http://127.0.0.1:8650 (use Edge or Chrome).
Close the black window to stop it.

## Takes
1. **Film the take with the phone's camera** (1080p, 30 fps).
2. **Send it:** open the studio on the phone, go to **Act**, then **Takes**, pick the scene, then **Choose the video…** and pick the take.
   - It's stored exactly as filmed, in `pipeline\actors\performer\takes`.
   - Stay on the home Wi-Fi until it says it's sent.
3. **The check card** appears in about a minute:
   - **Casting tape: Ready, Has a note or Not yet**, and why (background, glare in your glasses, sound, framing).
   - The same for background swaps, character swaps and driving a cartoon character.
   - **For the next take:** what to change.
   - **Lines:** how many of your words were exact, and your cue pick-ups. The run is added to the scene too.
4. **Make a casting copy:** a ready-to-upload file named *Name_Role_Scene.mp4*.
   - It's trimmed from just before your first word to just after your last, and the volume is set once. Nothing else is changed: no filters, no edits.
   - Set the name under **Name on tapes**; it starts as *Performer*.
   - Watch or Download it on the take's page.
   - The scene and its takes are then reserved for casting, so they stay out of Studio Edit. **Reserved for casting** on the Projects page can undo that.
5. **Put me in a set:** pick a set and the studio swaps your background.
   - This is for fun and for your reel, never for casting tapes.
   - Short takes finish on the studio computer in roughly 10 minutes per 5 seconds of take; long takes are prepared on Dad’s Laptop overnight. **What's cooking** shows the progress.

**Delete this take** moves the take and its card to `actors\performer\_deleted`. Casting copies and set versions stay.

## Script
In **Act**, open **Scenes** and press **+ New scene**. Paste a scene and press **Read script**. Either format works:
- Screenplay: the character name in CAPITALS on its own line, the dialogue under it.
- Simple: `MAYA: You told Mom I wasn't at practice.`

**Import script** (in Scenes) opens a file (.txt, .fountain or .docx) or a whole script just as it's written. Its title, characters and setting are kept but not read aloud. For a PDF, paste the text.

Under **Your part**, pick who you're playing, then choose a voice for each other character (▶ to preview).
"Load sample scene" gives you a short scene to try.

**Quick** voices are selected for new reader roles so you can rehearse right away. Saved choices stay in place.
Choose **Natural** in a reader's voice list when you want acting notes to shape the performance. They follow the stage directions in brackets, like `(not stopping)`
or `(small smile)`, and a character's age when the scene description gives it, like `MAYA (14)`.
- **They take a little time to prepare.** The studio prepares selected natural lines in small groups,
  which can take several minutes. Check the progress under the cast. You can practice while you wait.
- **You don't have to wait.** Until a line is ready, a quick voice reads it.
- **Quick** voices (the last group in the list) are instant, but they read every line the same way.
- **The voices are picked in order, not by character.** If a girl's part gets a male voice, change it in the list.
- **The only native-English natural voices are male** (Aiden and Ryan). The female voices may have a slight accent.
- **Directed** voices are at the top of the list when they are switched on (a grown-up does that on the Family Desktop): eight made-up people, such as a mom, a teacher or a villain. They act out the
  direction in brackets, so `(furious, shouting)` gets more than `(angry, holding it back)`. Sad notes get a sigh and pauses, scared ones get real panic, and
  whispers are half breath. Each person has a scared, an angry and an excited sample of their own voice, so big feelings come out every time. With no direction they react to
  the line before theirs. The first line in a new voice takes longer, because the voice is made then.

## Rehearse
The rehearsal settings are under **Rehearsal settings**, below the Start button.
- **My lines on screen:** show them, first letters only (great for learning), or hidden (off book).
- **Hands-free** listens for you to finish your line, then the reader answers. **I press Space** is for when you want full control.
  - **It moves on after you've been quiet for the time set in "Reader waits after I stop talking"** (1.2 s to start with). A short breath or beat doesn't count.
  - **If it still cuts into a long dramatic pause, raise that setting.** Press ← to go back a line.
  - **At Start it listens to the room for a second, so stay quiet until your first line.**
  - **It learns as you go.** Pauses you take and then carry on from teach it your rhythm. If it cuts in and you press ← within 5 seconds, it waits a little longer from then on.

**Sound check** (in **Your part**, about 15 seconds; do it while the natural voices prepare). Set up exactly as you'll rehearse, then press **Start sound check**:
1. **Stay quiet for 2 seconds.** It measures the room.
2. **The reader says one sentence.** It measures how loud the reader is in the mic and how long the echo lasts.
3. **Say the line it shows you, the way you'd perform it.** It measures how loud you are, how soft you get, and how fast you talk.

It tells you if the room is noisy, the reader is too loud, or the mic is too far away or too close. Hands-free then uses your measurements, so soft endings and slow lines aren't cut off.

The results are saved on that device. Redo it after you move rooms, change the volume, or switch mics.
- Stuck? Press **Line!** or **L** (or wait about 9 seconds) and your line appears.
- **← Back** or the **←** key goes back a line. **Stop** or **Esc** stops.
- Allow the microphone the first time the browser asks.

### Filming a self-tape
Film on the phone (tripod, eye level, plain wall behind you). Let the laptop be the reader, just off-camera.
Turn the reader down so you're the loudest voice on the tape. Casting wants the real you: no filters or AI changes on tapes you send.

## Line check
After a recorded run, the check starts on its own. To check a phone take, open its scene, go to **Line check**, choose the video file and press **Check this take**. Every check is added to that scene's list of runs.
- Red struck-through words were missed or changed; yellow shows what you said instead.
- **Pick-up** is the gap between the cue and your first word. Over about 1 second reads as slow, unless the pause is a choice.
- Use speakers (not headphones) when recording, so the reader's lines are on the take and pick-ups can be measured.

The checker writes casual speech its own way ("gonna" may become "going to"), so treat tiny differences with common sense.

## Cartoons

Open **Cartoons**, then **Stories**. Your cartoons are built shot by shot. A shot is one picture: where it happens, who's there, and what they say.

1. **+ New cartoon** and give it a name, then **+ Add a shot**. Or press **Cartoon from script** and bring in a whole script: you choose who plays each part.
2. **Who's in it:** tap characters from your Library (**Me** is you), left to right as they'll stand. **‹** moves
   one left, **✕** takes one out, **Done** closes the list. Tap a name (**⇄**) to swap that character for another: their
   lines, voice, part and pictures follow, in every shot or only this one.
3. **Where:** tap one of your backgrounds, **Describe a place** (✨ Help me describe it works here too), or
   **My own picture** to upload your own drawing. Then **Make the picture** (about a minute; a described place takes
   a minute or two). If you change who's in it or where, the shot says its picture is out of date.
   **Use a picture from another shot** brings in one you already have. Copying a shot (**⧉**) or adding one brings the
   last picture along too.
4. **Lines:** **+ Add a line**, choose who says it, type the words. **Enter** starts the next line with the next
   person. Your lines are yellow with a **Record** button (allow the microphone). Silence at each end is trimmed and
   the level is set for you; old takes are kept in the project's `work\_old` folder.
   Every line can have a **face** and a **pose**. A script you bring in gets them chosen for you: change any that
   aren't right. For lines you typed yourself, press **Choose faces and poses for me** under the shots.
   Some poses say **(with the mug)** or **(with the clipboard)**: in one shot, use only those, or none of them.
5. **How they move** (optional): a few words like "Dad waves, Father Figure nods slowly". What your script says happens
   is shown there too, under **In the script**.
6. **Still to do** lists what's missing. Tap an item to go straight to it. If you skip a step, the shot shows that too.
7. **Make your cartoon**, one way or both. Neither replaces the other:

   | | Drawn version | Animated version |
   |---|---|---|
   | How it looks | The characters' own drawings act it out | Each shot's picture turned into moving video |
   | Uses | Your faces and poses | The picture and **How they move**, not the faces and poses |
   | Time | Minutes | About 2 hours per finished minute, usually ready in the morning |
   | Made on | Family Desktop | Dad’s Laptop, when it has been free for 10 minutes |

   Both make any missing voices first, on Dad’s Laptop, and both add captions.

Whenever something needs Dad’s Laptop, a notice appears on whatever page you're on, with **Start it now**.

Shots can be moved (**↑ ↓**), copied (**⧉**) and deleted. **✂ New shot from here** between two lines cuts a shot in two,
and **Join with shot 2** puts two together. **Make shots from the script…** (under the shots) brings back lines and quiet
shots that were taken out, or arranges everything again with short, medium or long shots. **Undo** is next to it.

Changing things later is fine, even while something is being made: lines and shots that didn't change keep their voices
and animation, and only what changed is made again. Finished films have a link to **Studio Edit**.

**Voices:** a character uses their usual voice: the one chosen on their card in the Library, or a saved voice with their
own name, or else a new one from their description. Under **Voices** in a cartoon you can change anybody's voice for
that cartoon only: a saved one, one you describe, or (for your own part) your recording. A finished cartoon keeps the
voice it was made with. If the saved voice is changed later, the cartoon says so and offers **Use the new voice**.

**Direct your cartoon** (at the top) has five small steps for choosing what a shot should say.
**View as script** shows the script the storyboard writes for the studio. Your voice is only ever used for your own
lines; it is never copied into a voice model.

Family projects (made by a grown-up) still open as a script with the step-by-step buttons.

## Library (characters, backgrounds, pictures, voices)

It's in **Cartoons**, beside **Stories**.

- **Characters:** **+ New character**, give it a name and describe how it looks, then **Draw 3 designs** (a few
  minutes) and pick one. Or start from a picture: **Redraw my picture in studio style** turns a sketch, or a photo
  of an outfit, into 3 designs; **Use my drawing as it is** uses a finished drawing on a plain background, facing
  you, mouth visible. Set its size next to the family and what its voice sounds like. The family (Mom, Sibling,
  Performer, Dad) is always there.
- **Describing things:** say what you'd *see* (body, age, hair, each piece of clothing and its colours, jewelry),
  not a vibe or a person it's like: the studio can't draw "in the style of" or real people. **✨ Help me describe
  it** turns your own words into a description the studio can draw (it runs on the Family Desktop, nothing leaves the
  house; the first one each time takes up to a minute). **Undo** puts your words back.
- **A character who acts and talks:** under **+ New character**, describe a person (hair off the forehead, no glasses or
  moustache works best) and press **Draw one who acts and talks**. The studio computer draws them standing and in 10 gestures, about
  10 minutes, and steps aside between drawings when another job is waiting. If it can't, Dad’s Laptop draws them instead. The studio throws away drawings with extra hands or a covered mouth and tries again, but it can't
  see everything: look at each picture, press **Draw again** under any that's wrong, then **Looks right**. After that they're in
  every cartoon's **Who's in it** and work with **Make the drawn version**.
- **Picture only:** a character made with **Draw 3 designs** or from your own picture is one drawing. They can be in shot
  pictures and the animated version, but have no faces or poses and can't be in the drawn version. Press **Teach … to act**,
  with their name in it (in the Library or in the shot): about 10 minutes, then check the pictures and press **Looks right**. They keep their
  look, name, voice and cartoons. Changed your mind? **Keep the picture only**.
- **Changing things:** tap one of your characters to change its name, look, voice or size. **Draw 3 new designs**
  uses the new words; **More like this** under any design makes 3 close variations of it. Every round is kept
  under **Earlier designs**, so you can go back to one. A finished character stays in use until you pick a new
  design (or press **Keep the current one**). Backgrounds and voices have **Change it**: **Paint again** keeps
  the earlier picture so you can **Go back to it**; **Make 3 again** keeps your voice until you pick a new one,
  and offers to make the lines again in cartoons that use it.
- **Backgrounds:** describe it and **Paint it**, or use a picture. *For my cartoons* makes a tall painted scene.
  *For my takes* makes a wide set that shows up in Takes under **Put me in a set**.
- **Voices:** describe one and **Make 3 voices** (on Dad’s Laptop, often ready by morning), then keep the one you like.
  Or use a short recording of someone else who said it's OK. Your own voice is never made into a voice here.
- **In a cartoon:** characters and backgrounds you make here show up in every shot's **Who's in it** and **Where**,
  and each character speaks with the voice you gave it.

## What's cooking (on the Studio page)

**Activity** goes straight to it. Every job shows here. **Cancel** takes a waiting job out of the line, **Stop** ends one that's running,
**Try again** restarts one that failed, and **Clear** takes a finished or failed one off the list.
Buttons show a spinner while they work, a thin bar runs along the top, and a note says when a job has started.

Jobs for Dad’s Laptop normally wait until nobody has touched it for 10 minutes. **Run now** skips that wait: pick **All**,
**Just the next one** or **Next 2/3/5**, and Dad’s Laptop starts within 15 seconds. It isn't paused when someone uses
Dad’s Laptop, so it may be slow for them until it's done. It still needs the charger, and it waits if Dad’s Laptop is unplugged. It ends by
itself when its jobs are done, the line is empty, or after 8 hours. **Back to normal** ends it after the job that's
running.

## Hosting it on the Family Desktop for every device in the house
On the Family Desktop (once):
1. Copy this `selftape` folder to the Family Desktop, without the `venv` folder.
2. Right-click Start → **Terminal (Admin)**, go to the folder, and run `powershell -ExecutionPolicy Bypass -File .\host-setup.ps1`
3. If Python 3.13 or ffmpeg is missing, the script installs it with winget (accept the terms it shows).
   Choose a studio PIN (6+ digits). The script installs everything else, turns on HTTPS, opens
   the firewall for **Private** home networks only, and starts the studio whenever you log on to the Family Desktop.
4. In your router, reserve the Family Desktop's IP address so the address never changes.

On each laptop, tablet or phone (once):
1. Open `https://192.0.2.10:8650` (laptops can also use `https://studio-host.local:8650`; phones often
   can't look up `.local` names, so use the number there).
   The browser will warn about the certificate the first time: continue to the page, then open **Set up this device**.
2. Download the certificate and follow the steps for that device. Afterwards there's no warning and the microphone works.
   On a Samsung phone the certificate is under Settings > Security and privacy > More security settings >
   Install from device storage > CA certificate (the phone needs a screen lock).
3. Enter the PIN. That device stays signed in for 90 days. If it runs out while you are in the middle of something, a yellow bar
   says so. Keep that page open, enter the PIN in the new tab, and come back: your words are still there.
4. On the phone, use Chrome's menu > **Add to Home screen** so the studio opens like an app.

Notes:
- On the Family Desktop itself, `https://127.0.0.1:8650` opens without a PIN.
- 5 wrong PINs lock that device out for 10 minutes.
- The home certificate only works for the Family Desktop's own name and home-network addresses, so it can't be misused for other websites.
- To change the PIN: `venv\Scripts\python.exe network.py enable`, then restart the studio (log off and on, or run the "Self-Tape Studio" task).
- To stop hosting: `.\host-setup.ps1 -Remove` (as admin).

## Files
- `scenes\` holds the scene library, one small file per scene.
- `takes\` keeps every recorded run and its results. Delete anything you don't want kept.
- On another computer: copy this folder (without `venv`), then run `setup.ps1` once.
- **Natural voices** come from `..\tts\venv` and `..\tts\models\Qwen3-TTS-12Hz-1.7B-CustomVoice`, both sitting next to this folder, and need an NVIDIA graphics card.
  - They're rendered by `voice_worker.py`, kept in `cache\natural`, and logged to `cache\natural\voice-worker.log`.
  - Directed voices are optional: `directed_worker.py` with VoxCPM2 in `..\vox` (`venv` and `model\VoxCPM2`), and the people in `reader_voices.json`. Changing a description there makes a new voice.
  - Without the card or those folders, the studio quietly uses the quick voices.
  - On the Family Desktop, the worker asks ComfyUI to unload its models only when nothing is rendering. If a render is running, it waits and tries again every minute.


## Write, save and reuse in a cartoon

- **Script: write or edit** (top of the storyboard) holds the whole script. `Shot 1` starts a shot, `DAD (scared): Who's there?` is a line, and you are `ME`. You can also paste a whole script just as it's written: a title, runtime, character list and setting at the top are kept but not spoken, and names that aren't in the Library ask who plays them. **Save a copy in Scenes** keeps it as a script, and so does **Save this script** in the window for bringing one in. Lines and shots you don't change keep their pictures, places and recordings.
- **Save now**, **Save as a new storyboard** and **Save to a project** are at the top too. Everything also saves by itself.
- **Pictures:** changing the words, the people or the place offers **Make the picture again**. **Make a different picture** tries again with the same words, and the button under the shots, like **Make the 3 pictures**, does every one that's missing or out of date.
- **Many places?** Once there are more than 8, a shot shows a few (this cartoon's, your favorites and the newest) and **All places** opens the full list with a search box. In the Library you can **Rename** a place, mark it **☆ Favorite** or **Put away** the ones you don't need. Shots that use it keep it, and deleting a place says which ones do.
- **Places:** when you describe a place, the empty room is saved as a background. Pick it under **Where** in any shot, or find it in the Library, which also shows every shot picture and the background it uses.
- **On every page** there is a line and a bar for each thing being made, with how long is left, and a line for each one waiting, with when it starts. When it's ready, a notice has a link to it. New voices, places and characters show up by themselves on the page you have open.

## Check a cartoon before rendering

Save your shots. **Preview saved storyboard** plays available audio with stills. Caption-only lines use estimated timing. **Make the voices** makes only the voices. When they're ready, preview again. **Make the drawn version** or **Make the animated version** makes the film.

Under **What's cooking**, every job says which computer it's on, Family Desktop or Dad’s Laptop. **Clear all finished** empties the list of finished jobs. Everything they made stays, and so do their records.
