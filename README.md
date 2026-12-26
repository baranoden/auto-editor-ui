# Auto-Editor UI

A Windows interface for [**auto-editor**](https://github.com/WyattBlue/auto-editor), which cuts the silences out of videos. See what gets cut, play it back and correct it by hand before you export. Your original file is never changed.

**[Download Auto-Editor-UI.exe](https://github.com/baranoden/auto-editor-ui/releases/latest/download/Auto-Editor-UI.exe)**

![The app marks the silences in a 38-second video, plays it back skipping them, and a section is then selected and cut by hand. The result is 19 seconds long.](docs/demo.gif)

## Installing

Download `Auto-Editor-UI.exe` from this repository's Releases page and open it. There is nothing to install, and you don't need Python. It runs on 64-bit Windows 10 and 11.

- Windows may say it protected your PC, because the file isn't signed. Choose **More info**, then **Run anyway**.
- On first use it downloads auto-editor (44 MB) from [its author's release page](https://github.com/WyattBlue/auto-editor/releases) and checks it.
- You can drop a video on the file to open it. Closing the window stops the program.
- When it opens, it asks GitHub whether there is a newer version. Turn that off under Output > Advanced.
- To update, replace the file with a newer one. auto-editor, speech models, your edits and settings live in `%LOCALAPPDATA%\Auto-Editor UI`; delete that folder too if you stop using the app.

## Using it

**Cut the silences.** Drop a video on the window and the timeline shows what stays (yellow) and what goes (dark). Set how loud counts as speech with *Sound threshold*, then press Play to watch it with the cuts applied.

**Correct it by hand.** Drag over a range to cut it, keep it or give it an effect. Double-click a section to flip it. Your edits are saved as you go and come back when you open the same video again, even if you renamed or moved it.

![A range selected on the timeline, with a menu offering Cut, Keep, Effect and Back to automatic.](docs/select.png)

**Cut words.** Transcribe the video with one word per line, choose *Sound, except these words* in the Cut tab and type the words, or tick the filler words the app found, such as "you know" or "basically". It knows common ones in English, Turkish, German, French and Spanish. Here every "basically" is cut, shown in gray.

![The timeline with two words inside the speech marked gray, to be cut.](docs/words.png)

**Check the cuts.** *Hear next cut* and *Hear previous cut* (keys `.` and `,`) play just the seconds around each cut, with the cut applied.

**Subtitles, effects and export.** Make subtitles on your own computer, add zooms, text or burned-in subtitles, and export a video or a project for Premiere, DaVinci Resolve, Final Cut Pro, Shotcut or Kdenlive.

| Subtitles | Effects | Output |
|---|---|---|
| ![Subtitles tab with the speech model, the language and the list of words.](docs/subtitles.png) | ![Effects tab with burned-in subtitles added to the kept parts.](docs/effects.png) | ![Output tab set to a DaVinci Resolve project.](docs/output.png) |

## Credit

All cutting, analysis, effects, transitions, transcription and exporting is done by **[WyattBlue/auto-editor](https://github.com/WyattBlue/auto-editor)**, made by [WyattBlue](https://github.com/WyattBlue) and contributors and released into the public domain (Unlicense). This project is an unofficial window on top of it. Its features follow that repository's docs and `skills/` folder.

## Running from source

Double-click `Auto-Editor UI.bat`, or drop a video on it. You need Python 3.9+ and no other packages. `python -m unittest discover tests` runs the tests, and `packaging/build.ps1` builds the `.exe`. Pushing a tag such as `v1.0.0`, matching `VERSION` in `app.py`, builds it on GitHub and prepares a draft release.

## Where each skill lives

| Skill | In the interface |
|---|---|
| auto-editor | Cut tab, timeline, microphone recording |
| auto-editor-effects | Effects tab |
| auto-editor-transitions | Transition tab |
| auto-editor-transcribe | Subtitles tab, cutting by word |
| auto-editor-export | Output tab, opening `.v1/.v2/.v3/.xml/.fcpxml/.edl` |

Options without a control can be typed into Output > Advanced > Extra options.

## Features that need a license

auto-editor's `add` action (overlays) and output above 3200×1800 need an auto-editor license.

## Speech models (optional)

Transcription uses auto-editor's built-in Whisper support, which needs a model file. The Subtitles tab downloads one on request from [ggerganov/whisper.cpp](https://huggingface.co/ggerganov/whisper.cpp) (MIT), checks it, and lets you delete it again. Models are not part of this repository, and nothing else needs them.

Whisper's word times drift around pauses, so `wordfit.py` moves them to where speech is actually heard. Cutting words relies on that, and needs a transcript with one word per line.

## License

[MIT](LICENSE), for this interface. auto-editor and the speech models have their own licenses.
