# Auto-Editor UI

A local interface for [**auto-editor**](https://github.com/WyattBlue/auto-editor).

## Credit

All cutting, analysis, effects, transitions, transcription and exporting is done by **[WyattBlue/auto-editor](https://github.com/WyattBlue/auto-editor)**, made by [WyattBlue](https://github.com/WyattBlue) and contributors and released into the public domain (Unlicense). This project is an unofficial window on top of it. Its features follow that repository's docs and `skills/` folder.

## Installing

Download `Auto-Editor-UI.exe` from this repository's Releases page and open it. There is nothing to install, and you don't need Python. It runs on 64-bit Windows 10 and 11.

- Windows may say it protected your PC, because the file isn't signed. Choose **More info**, then **Run anyway**.
- On first use it downloads auto-editor (44 MB) from [its author's release page](https://github.com/WyattBlue/auto-editor/releases) and checks it.
- You can drop a video on the file to open it. Closing the window stops the program.
- To update, replace the file with a newer one. auto-editor, speech models and settings live in `%LOCALAPPDATA%\Auto-Editor UI`; delete that folder too if you stop using the app.

## Running from source

Double-click `Auto-Editor UI.bat`, or drop a video on it. You need Python 3.9+ and no other packages. `packaging/build.ps1` builds the `.exe`. Pushing a tag such as `v1.0.0`, matching `VERSION` in `app.py`, builds it on GitHub and prepares a draft release.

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
