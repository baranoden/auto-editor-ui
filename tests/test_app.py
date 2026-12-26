"""python -m unittest discover tests"""
import array
import json
import math
import os
import re
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
tmp = tempfile.TemporaryDirectory()
TMP = Path(tmp.name)
os.environ["AUTO_EDITOR_UI_DATA"] = str(TMP / "data")

import app  # noqa: E402
from wordfit import fit_words, speech_threshold, trim_cues  # noqa: E402

# The settings a new user starts with, read from the interface itself
DEFAULTS = re.search(r"const DEFAULTS = (\{.*?\n\});", (ROOT / "ui/app.js").read_text("utf-8"), re.S)[1]


def tone(path, parts, rate=16000):
    """A .wav of (seconds, loudness) parts."""
    data = array.array("h")
    for seconds, volume in parts:
        data.extend(int(32767 * volume * math.sin(i * 0.17)) for i in range(int(seconds * rate)))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())
    return path


def media(name="a.mp4", **more):
    path = TMP / name
    path.touch()
    return {"id": "1", "path": str(path), "name": name, "dir": str(TMP), "kind": "media", "tb": "30/1",
            "duration": 10, "video": None, "audio": 1, "manual": [], **more}


class WordTimes(unittest.TestCase):
    # Speech at 1.0-1.6, 1.6-2.2 and, after a pause, 4.0-4.6 s
    levels = [0.3 if 50 <= i < 110 or 200 <= i < 230 else 0.001 for i in range(300)]

    def test_word_in_a_pause_moves_to_the_speech(self):
        words = [{"start": 1.0, "end": 1.6, "text": "hello"}, {"start": 1.6, "end": 2.2, "text": "there."},
                 {"start": 2.4, "end": 4.5, "text": "again"}]
        fitted = fit_words(words, self.levels, 50)
        self.assertEqual([w["text"] for w in fitted], ["hello", "there.", "again"])
        self.assertAlmostEqual(fitted[2]["start"], 4.0, delta=0.1)
        self.assertTrue(all(a["end"] <= b["start"] for a, b in zip(fitted, fitted[1:])))

    def test_silence_only_keeps_the_original_times(self):
        words = [{"start": 1.0, "end": 1.5, "text": "hello"}]
        self.assertEqual(fit_words(words, [0.0] * 300, 50), words)
        self.assertEqual(fit_words([], self.levels, 50), [])

    def test_lines_lose_the_silence_at_their_edges(self):
        cue, = trim_cues([{"start": 0.2, "end": 3.5, "text": "hello there"}], self.levels, 50)
        self.assertAlmostEqual(cue["start"], 1.0, delta=0.05)
        self.assertAlmostEqual(cue["end"], 2.2, delta=0.05)

    def test_quiet_recordings_get_a_lower_threshold(self):
        self.assertEqual(speech_threshold([0.5] * 100), 0.04)
        self.assertAlmostEqual(speech_threshold([0.05] * 100), 0.01)


class CuttingWords(unittest.TestCase):
    def cut(self, words, spoken, manual=()):
        found = [{"start": float(i), "end": i + 0.5, "text": t} for i, t in enumerate(spoken)]
        with mock.patch.object(app, "cues", return_value={"cues": found}):
            return app.word_cuts(media(), {"words": words}, manual)

    def test_ignores_case_punctuation_and_length(self):
        self.assertEqual(self.cut("umm", ["Ummmm,", "yes"]), ["0,15"])
        self.assertEqual(app.spoken_form("IŞIK"), app.spoken_form("ışık"))

    def test_phrases(self):
        self.assertEqual(self.cut("you know", ["you", "are", "You", "know,"]), ["60,105"])

    def test_a_range_kept_by_hand_wins(self):
        self.assertEqual(self.cut("so", ["so", "so"], [{"kind": "keep", "start": 0, "end": 20}]), ["30,45"])

    def test_needs_words(self):
        with self.assertRaises(app.UserError):
            self.cut(" , ", ["so"])


class Fillers(unittest.TestCase):
    def count(self, text):
        found = [{"start": i, "end": i + 1, "text": t} for i, t in enumerate(text.split())]
        with mock.patch.object(app, "cues", return_value={"cues": found}):
            return {c["word"]: c["count"] for c in app.fillers(media())}

    def test_counts_in_the_spoken_language(self):
        self.assertEqual(self.count("Yani, bu çok güzel ve şey... yani ne bileyim bir de"),
                         {"yani": 2, "şey": 1, "ne bileyim": 1})
        # "also" is a filler in German, "este" in Spanish
        self.assertEqual(self.count("So the thing is, you know, like Ummmm, it is also the este"),
                         {"you know": 1, "like": 1, "umm": 1})

    def test_needs_one_word_per_line(self):
        with mock.patch.object(app, "cues", return_value={"cues": [{"start": 0, "end": 1, "text": "a whole line"}]}):
            with self.assertRaises(app.UserError):
                app.fillers(media())


class DroppedFiles(unittest.TestCase):
    def find(self, item, **places):
        with mock.patch.object(app, "explorer", return_value={"selected": [], "folders": [], "known": [], **places}):
            return app.find_dropped([item])

    def test_finds_only_the_same_file(self):
        folder = TMP / "drop" / "alt klasör"
        folder.mkdir(parents=True)
        path = folder / "çekim ı.mp4"
        path.write_bytes(b"12345")
        item = {"name": path.name, "size": 5, "modified": path.stat().st_mtime * 1000}
        for places in ({"selected": [None, str(path)]}, {"folders": [None, str(folder)]}, {"known": [str(TMP)]}):
            self.assertEqual(self.find(item, **places), ([str(path)], []))
        self.assertEqual(self.find({**item, "size": 6}, selected=[str(path)]), ([], [path.name]))
        self.assertEqual(self.find({**item, "modified": 0}, selected=[str(path)]), ([], [path.name]))
        self.assertEqual(self.find(item), ([], [path.name]))


class SavedEdits(unittest.TestCase):
    manual = [{"kind": "cut", "start": 3, "end": 9}]

    def test_survive_a_rename_and_clear(self):
        f = media("one.mp4")
        Path(f["path"]).write_bytes(b"video" * 50000)
        app.save_edits(f, self.manual)
        moved = Path(f["path"]).rename(TMP / "Şarkı ı.mp4")
        self.assertEqual(app.load_edits(moved), self.manual)
        app.save_edits({**f, "path": str(moved)}, [])
        self.assertEqual(app.load_edits(moved), [])

    def test_do_not_leak_to_another_video(self):
        f = media("two.mp4")
        Path(f["path"]).write_bytes(b"a" * 200000)
        app.save_edits(f, self.manual)
        other = TMP / "three.mp4"
        other.write_bytes(b"a" * 199999 + b"b")
        self.assertEqual(app.load_edits(other), [])

    def test_a_damaged_file_is_ignored(self):
        path = TMP / "four.mp4"
        path.write_bytes(b"four")
        app.EDITS.mkdir(parents=True, exist_ok=True)
        app.edits_file(path).write_text("{", "utf-8")
        self.assertEqual(app.load_edits(path), [])


class Updates(unittest.TestCase):
    def latest(self, tag):
        reply = mock.MagicMock()
        reply.__enter__.return_value.read.return_value = json.dumps({"tag_name": tag}).encode()
        with mock.patch.object(app, "VERSION", "1.9.0"), mock.patch("urllib.request.urlopen", return_value=reply):
            return app.newer_release()

    def test_compares_numbers(self):
        self.assertEqual(self.latest("v1.10.0"), "1.10.0")
        self.assertEqual(self.latest("v1.9.0"), "")
        self.assertEqual(self.latest("v1.8.9"), "")
        self.assertEqual(self.latest("nightly"), "")

    def test_offline_is_silent(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError):
            self.assertEqual(app.newer_release(), "")


class TranscriptProgress(unittest.TestCase):
    def test_reads_the_last_time(self):
        srt = TMP / "part.srt"
        self.assertEqual(app.transcribed_until(srt), 0)
        srt.write_text("")
        self.assertEqual(app.transcribed_until(srt), 0)
        srt.write_text("1\n00:00:00,000 --> 00:00:02,000\na\n\n" * 500 + "2\n01:01:00,000 --> 01:01:01,500\nb\n")
        self.assertEqual(app.transcribed_until(srt), 3661.5)


@unittest.skipUnless(app.ENGINE, "auto-editor.exe is not in the project folder")
class WithEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.file = app.open_file(tone(TMP / "tone.wav", [(2, 0.5), (3, 0), (2, 0.5)]))
        # DEFAULTS is JavaScript: quote its keys and drop comments and trailing commas
        text = re.sub(r"//.*", "", DEFAULTS)
        text = re.sub(r"([{,]\s*)(\w+):", r'\1"\2":', text)
        cls.settings = json.loads(re.sub(r",(\s*[}\]])", r"\1", text))

    def kept(self, manual=(), **settings):
        chunks = app.analyze(self.file, {**self.settings, **settings}, list(manual))
        top, _, bottom = self.file["tb"].partition("/")
        return sum(b - a for a, b, speed in chunks if speed < app.CUT) / (int(top) / int(bottom or 1))

    def test_silence_is_cut(self):
        self.assertAlmostEqual(self.kept(before=0, after=0), 4, delta=0.2)

    def test_everything_and_nothing(self):
        self.assertAlmostEqual(self.kept(method="all"), 7, delta=0.1)
        self.assertEqual(self.kept(method="none"), 0)

    def test_manual_ranges_win(self):
        self.assertAlmostEqual(self.kept([{"kind": "keep", "start": 60, "end": 150}], before=0, after=0), 7, delta=0.2)
        self.assertAlmostEqual(self.kept([{"kind": "cut", "start": 0, "end": 30}], before=0, after=0), 3, delta=0.2)


class WordsAndEffects(WithEngine):
    def test_words_are_cut_inside_an_effect_range(self):
        found = [{"start": 0.5, "end": 1.0, "text": "um"}, {"start": 1.0, "end": 2.0, "text": "yes"}]
        zoom = {"kind": "fx", "start": 0, "end": 60, "fx": [{"name": "volume", "args": ["0.5"]}]}
        with mock.patch.object(app, "cues", return_value={"cues": found}):
            plain = self.kept(method="wordcut", words="um", before=0, after=0)
            self.assertAlmostEqual(plain, 3.5, delta=0.2)
            self.assertAlmostEqual(self.kept([zoom], method="wordcut", words="um", before=0, after=0), plain, delta=0.05)
            keep = {"kind": "keep", "start": 0, "end": 60}
            self.assertAlmostEqual(self.kept([keep], method="wordcut", words="um", before=0, after=0), 4, delta=0.2)


def tearDownModule():
    tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
