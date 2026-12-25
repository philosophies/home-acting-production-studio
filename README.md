# Home Acting & Production Studio

By Self Tape Studio & Academy.

A private studio for one household. A young actor can practice a scene with a reader, film takes, keep track of
progress, turn a script into a cartoon and cut a finished video, on a phone, tablet or laptop at home.

Everything runs on your own Windows computers. There is no account, no cloud service and no running cost.

## What it does

| Page | What you do there |
|---|---|
| **Act** | Keep scripts, mark your part, prepare it, and rehearse with a computer voice that reads the other parts. Record, and see which words were different |
| **Takes** | Send a video from the phone. Get a check of light, sound, framing and lines, and a clean casting copy |
| **Cartoons** | Turn a script into a storyboard, give each character a voice, and draw or animate it |
| **Edit** | Cut, title, color and mix finished videos |
| **Learn** | Twelve modules and eight workshops about acting and filmmaking |

## Safety and privacy

- The Studio is made for a home network. **Never open it to the internet**, and don't forward its port on the router.
- `selftape/host-setup.ps1` asks for a PIN, makes the HTTPS certificates and opens the Windows firewall for the home network only.
- Takes that are reserved for casting are kept out of creative effects. A casting copy changes only the trim and the loudness,
  and leaves out where the video was filmed.
- Don't clone the face or voice of a real performer.
- `.gitignore` leaves out everything except source files. Even so, look at `git status` before each commit: scripts, takes, drawings,
  voices, PINs and certificates of real people never belong in a repository.

## What you need

- Windows 11, Python 3.13 and FFmpeg. `setup.ps1` offers to install Python and FFmpeg if they are missing, and downloads the reader's
  voice (about 350 MB) and the listening model (about 480 MB).
- Chrome or Edge on the devices. Android Chrome has been tested. **iPhone, iPad and Safari have not.**
- For cartoons: [ComfyUI](https://github.com/comfyanonymous/ComfyUI), an NVIDIA card and the models named in
  [pipeline/README.md](pipeline/README.md). None of them is included.
- For the timeline in Edit: a build of Vlo 0.3.2, which is not included either. Without it, the simple editor is used.

## Start it

On one computer, for a try:

1. In a PowerShell window, open the `selftape` folder and run `.\setup.ps1`.
2. Open `Start Self-Tape Studio.cmd`. It answers only on that computer.

For the whole house, run `.\host-setup.ps1` as administrator on the computer that stays on. Read the file first: it changes the
firewall and starts the Studio whenever you log on.

[HOW TO USE](selftape/HOW%20TO%20USE.md) explains the pages. [SCRIPTS](docs/SCRIPTS.md) explains importing a script.

## Set it up for your home

This code comes from a studio that runs on two computers, and some names are still written in it. They are placeholders:

| In the code | Put in |
|---|---|
| `STUDIO-HOST` | The name of the computer that stays on |
| `192.0.2.10`, `192.0.2.20` | The addresses of the two computers on your network |
| `C:\HomeActingStudio`, `D:\HomeActingStudio` | Where the project is on the second and on the first computer. Many places can be set with `VP_ROOT`, `VP_DATA` and `VP_ROG_QUEUE` |
| `performer`, `mom`, `dad`, `sibling` | The folders of the characters in `pipeline/cast/family`. No drawings are included |

"Ryzen" and "ROG" in names and notes mean the computer that stays on (8 GB graphics card) and the stronger one that helps
with long jobs (12 GB). On screen they are "Family Desktop" and "Dad's Laptop".

## Tests

[tests/full/README.md](tests/full/README.md) explains them. They use a disposable Studio with made-up scenes. The browser tests need
Node and Playwright (`NODE_PATH`), and Chrome. Most tests need the Python of `selftape/venv`. The cartoon walks need a folder with
your own characters (`VP_TEST_CAST`).

If the programs and models are not in `C:\HomeActingStudio`, say where they are with `VP_ROOT`, `VP_TOOLS_ROOT`, `VP_TTS_DIR`,
`VP_PY`, `VP_PIPE_PY` and `VP_TTS_PY`.

## License

Copyright (C) 2026 Self Tape Studio & Academy

This program is free software: you can redistribute it and/or modify it under the terms of the GNU Affero General Public License,
version 3, as published by the Free Software Foundation. It comes without any warranty. The full text is in [LICENSE](LICENSE).

In short: you may use, change and share it. If you share it, or let others use a changed version over a network, you have to offer them
your source under the same license.

The parts made by others keep their own terms: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
