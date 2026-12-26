# Auto-Editor UI

A local interface for [**auto-editor**](https://github.com/WyattBlue/auto-editor).

## Credit

All cutting, analysis, effects, transitions, transcription and exporting is done by **[WyattBlue/auto-editor](https://github.com/WyattBlue/auto-editor)**, made by [WyattBlue](https://github.com/WyattBlue) and contributors and released into the public domain (Unlicense). This project is an unofficial window on top of it. Its features follow that repository's docs and `skills/` folder.

## Opening it

Double-click `Auto-Editor UI.bat`, or drop a video on it. You need Python 3.9+ and `auto-editor.exe` in this folder; nothing else to install. Closing the window stops the program.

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

Transcription uses auto-editor's built-in Whisper support, which needs a model file. The Subtitles tab downloads one on request from [ggerganov/whisper.cpp](https://huggingface.co/ggerganov/whisper.cpp) (MIT) into `models/`, checks it, and lets you delete it again. Models are not part of this repository, and nothing else needs them.

Whisper's word times drift around pauses, so `wordfit.py` moves them to where speech is actually heard. Cutting words relies on that, and needs a transcript with one word per line.
