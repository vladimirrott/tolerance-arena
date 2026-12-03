# README media

The README carries short animated GIFs. Each one is a recording of a real execution of the prototype, and one command regenerates all of them. This file says what is built, how a clip is recorded, which rules every clip follows and how to add one. Issue 57 tracks the work.

## Clips

| Clip | Kind | What it shows | State |
|---|---|---|---|
| `core-story` | terminal, `scripts/readme-media/core-story.tape` | `arena sweep` on four angles reads `no_failure_found`, `arena search` finds the 0.8 mm gap at 45 degrees, `arena replay` of the stored bundle prints `replay: match` | recorded, in the README |
| real CAD | terminal | `arena assembly validate` and the search and replay of a STEP sample (issues 55, 56) | not recorded in part one |
| viewer, pose | browser | the two pieces turn through the joint range and the gap readout falls below the requirement | not recorded in part one |
| viewer, gap map | browser | the gap map of the whole box and a click on a cell that jumps to that pose | not recorded in part one |
| analyst | browser | the coverage map of a recorded run, or the omission ranking with its result IDs | not recorded in part one |
| prose to fixture | browser or terminal | a mechanism described in words and the measured dimensions it confirms | not recorded in part one |

A clip that depends on a feature that does not exist stays unrecorded. The missing feature is reported, never imitated.

## Regenerate

```sh
bash scripts/readme-media/build.sh            # every clip, GIF and poster into assets/media/
bash scripts/readme-media/build.sh --only core-story
bash scripts/readme-media/build.sh --mp4      # also keep full-resolution masters in runs/readme-media/masters/
```

`runs/` is not committed, so the masters stay local, for example for a demo video. The committed GIFs and posters are the artifact.

The build needs `vhs`, `ttyd`, `ffmpeg`, `ffprobe` and a Chromium browser (`google-chrome`, `chromium`, `chromium-browser` or `chrome`) on `PATH`. None is a repository dependency. The build looks for each one before it records anything, prints every missing tool as `!! missing tool: NAME` and exits with status 3. It makes no network call of its own and needs a browser that is already installed: it refuses to start without one instead of leaving `vhs` to look for one. The clip was recorded with vhs v0.11.0 and ffmpeg 8.0.1.

Exit status: `0` built, `1` a clip failed, `2` bad arguments, `3` a tool is missing.

## How a terminal clip is recorded

1. The build empties `runs/readme-media/work/NAME/` and runs `NAME.setup` there. The setup file lists one allowlisted `arena` command per line (for the first clip, `arena fixture rotating-pin --output .`, which writes `mechanism.yaml`). Setup output never reaches the screen.
2. `vhs` records `NAME.tape` with the working directory set to that folder. The recording environment is built with `env -i`: a fixed `PATH` (a folder holding `arena`, `ttyd` and the browser, then `/usr/bin` and `/bin`), `HOME` set to the empty working directory, the prompt `$ `, and no other variable. The environment holds no API key, so the replay in `core-story` cannot reach a model, and `arena replay` imports no model code.
3. The tape types real commands into a real shell. The wait for each result sits between `Hide` and `Show`, so the GIF skips it.
4. The build reads the terminal text that `vhs` dumps next to the video. It refuses the clip when the text holds a home path, the repository path, the user name, the host name, `PATH=`, `HOME=`, an `API_KEY` name or a string shaped like a key, and when a line of `NAME.expect` is absent. Each line of that file is a result the caption names, so a clip cannot claim something the run did not print.
5. `ffmpeg` scales the recording to at most 960 px wide, resamples it to 12 frames per second, builds a 64-colour palette with `palettegen` and applies it with `paletteuse`. The poster is the last frame of the recording as a PNG of the same size.
6. The GIF is exactly as long as the line `# length: SECONDS` at the top of the tape says. A busy machine types and records at slightly different speeds, so two recordings of one tape differ by up to a few seconds. The build holds the last frame of a shorter recording, and cuts the end of the final hold from a longer one. It refuses the clip unless the picture is identical from 1.5 s before the cut to the end, so a cut never removes anything that moved, and the result stays on screen for at least 1.5 s. Two builds therefore give the same frame count and duration.

The tape draws the terminal at the size of the GIF (960 by 560 px, font size 14). A larger canvas made `vhs` miss frames on a busy machine, and the clip came out shorter than its script. The master that `--mp4` keeps is the unscaled recording at 25 frames per second, and the GIF is that recording at 12 frames per second.

A clip that is not a terminal recording is `NAME.record.sh`. The build runs it in an empty working directory with `RM_NAME`, `RM_MASTER` (the mp4 it must write) and `RM_TEXT` (optional text of what was on screen, checked against `NAME.expect`). A line `# needs: node chromium` in its first 20 lines makes the build look for those tools first. A Playwright script for a viewer clip fits that contract, and the GIF stage is the same.

## Colours

The terminal uses the dark tokens of `web/src/theme/tokens.css`, which `.kiro/steering/design.md` makes the design source: background `#101418`, text `#e6eaef`, muted `#a7b0ba`, border `#2b333d`, the gap colour `#4cc2ff` and the violation colour `#ff7a70`. There is no pure black, no pure white, no window frame and no logo. The CLI prints no colour codes, so the two signal colours stay unused in this clip.

## Rules every clip follows

- A clip is a real run. A tape holds no fabricated output, and `Set PlaybackSpeed` is the only way to change speed.
- A cut or a speed change is named in the caption. A tape with `Hide` needs the words `waiting cut`, and `Set PlaybackSpeed 4` needs `sped up 4x`. The contract test enforces both.
- No on-screen sentence claims that a model beats numerical search. The tape types only the commands of the allowlist, so the screen holds what the CLI printed.
- No secret, home path, user name, host name or environment dump appears. The recording environment, the allowlist and the terminal-text scan above exist for this.
- No third-party logo, trademark or music.
- The caption names the command and the ID of the result the clip ends on, and links the script that records it. The alt text describes the content.
- No claim that a person reviewed a clip. A reader can say so in the commit message after watching it.

## Limits

| Limit | Value |
|---|---|
| Width | at most 960 px |
| Length | at most 20 s |
| Frame rate | at most 15 frames per second (the shortest allowed frame delay is 7 centiseconds) |
| One GIF | at most 3 MB |
| All GIFs together | at most 12 MB |
| Flashing | none faster than 3 Hz (checked by hand, see below) |
| Loop | forever |

`tests/test_readme_media.py` reads each GIF in pure Python and checks width, length (within 0.1 s of the declared `# length:`), frame delays, loop, size and the posters. It also fails on a GIF the README does not reference, a README image without a file, an em dash or en dash in the README block or in the files of `scripts/readme-media/`, a tape that types a command outside the allowlist, a caption without a command, a result ID or a link to its script, and a caption ID that `NAME.expect` does not hold. The tape allowlist covers `verify`, `sweep`, `search`, `replay`, `reduce`, `report`, `omissions` and `assembly validate` or `assembly inspect`. `serve`, `doctor` and `fixture-from-prose` stay out: the first starts a server, the second prints the environment and the third calls a model. The test needs no recording tool. It does not check flashing: `ffmpeg -i assets/media/NAME.gif -vf signalstats,metadata=print:key=lavfi.signalstats.YAVG -f null -` prints the mean luma of every frame for that check.

## Add a clip

1. Write `scripts/readme-media/NAME.tape` (or `NAME.record.sh`) with a `# length: SECONDS` line, `NAME.setup` when the run needs files, and `NAME.expect` with the strings the run must print. End the recording with a hold of at least 2.5 s on the final result.
2. Run `bash scripts/readme-media/build.sh --only NAME` and read frames of the GIF at full size.
3. Add a block to the README between `<!-- readme-media:start -->` and `<!-- readme-media:end -->`: a `<picture>` with the poster for `prefers-reduced-motion`, the GIF with alt text, and a caption that holds the command in a `<code>` span, the result ID in a `<code>` span and a link to the script.
4. Run `.venv/bin/python -m pytest tests/test_readme_media.py`.
