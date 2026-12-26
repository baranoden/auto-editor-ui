"""Local interface for auto-editor. Uses only the Python standard library.

The engine that does all the work: https://github.com/WyattBlue/auto-editor

Usage: python app.py [file ...] [--port N] [--no-browser]
"""
import argparse
import base64
import hashlib
import json
import mimetypes
import os
import queue
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from wordfit import fit_words, speech_threshold, trim_cues

ROOT = Path(__file__).resolve().parent
UI = ROOT / "ui"
VERSION = "1.2.0"
LATEST = "https://api.github.com/repos/baranoden/auto-editor-ui/releases/latest"
FROZEN = getattr(sys, "frozen", False)  # running as the released .exe, as opposed to app.py
# The .exe keeps what it saves and downloads in the user's own folder, so replacing it with a newer one is safe
DATA = Path(os.environ.get("AUTO_EDITOR_UI_DATA")
            or (Path(os.environ["LOCALAPPDATA"]) / "Auto-Editor UI" if FROZEN else ROOT))
SETTINGS = DATA / "settings.json"
EDITS = DATA / "edits"  # cuts and effects made by hand, one file per video
TOKEN = secrets.token_urlsafe(24)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CUT = 99999.0
MEDIA_EXT = "*.mp4 *.mov *.mkv *.webm *.avi *.m4v *.ts *.flv *.wmv *.mp3 *.wav *.m4a *.flac *.ogg *.aac *.v1 *.v2 *.v3 *.xml *.fcpxml *.edl"
ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\]8;;.*?(?:\x1b\\|\x07)")

# export türü -> (auto-editor adı, uzantı)
TIMELINES = {
    "premiere": ".xml", "premiere-otio": ".otio", "resolve": ".fcpxml", "resolve-fcp7": ".xml",
    "final-cut-pro": ".fcpxml", "shotcut": ".mlt", "kdenlive": ".kdenlive", "edl": ".edl",
    "v1": ".v1", "v2": ".v2", "v3": ".v3",
}
CODECS = {"h264": "libx264", "h264_nvenc": "h264_nvenc", "hevc_nvenc": "hevc_nvenc"}
NAMED = ("premiere", "resolve", "final-cut-pro")  # zaman çizelgesi adı alabilenler
TIMELINE_INPUT = (".v1", ".v2", ".v3", ".xml", ".fcpxml", ".edl")
SUBS = (".srt", ".ass")
SAMPLE_DIR = Path(tempfile.gettempdir()) / "auto-editor-ui"


# Optional speech models. They are downloaded on request and never ship with the project.
MODELS = DATA / "models"
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/"
MODEL_LIST = {  # file: (label, bytes, sha256)
    "ggml-base.bin": ("Base, fastest", 147951465,
                      "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe"),
    "ggml-small.bin": ("Small, balanced", 487601967,
                       "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b"),
    "ggml-medium-q5_0.bin": ("Medium, more accurate", 539212467,
                             "19fea4b380c3a618ec4723c3eef2eb785ffba0d0538cf43f8f235e7b3b34220f"),
    "ggml-large-v3-turbo-q5_0.bin": ("Large v3 Turbo, most accurate", 574041195,
                                     "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"),
}


# The engine isn't bundled either: it comes straight from its author's release page
ENGINE_FILE = "auto-editor.exe"
ENGINE_DOWNLOAD = ("https://github.com/WyattBlue/auto-editor/releases/download/31.13.0/auto-editor-windows-x86_64.exe",
                   43717296, "fc56d3d9b787a9c675109216fb4817ef3d485d0751a4b30312de4ff8f03426b3")


class UserError(Exception):
    """Mesajı arayüzde gösterilecek hata."""


class EmptyTimeline(UserError):
    """Ayarlar her şeyi kesiyor."""


def find_engine():
    for local in (DATA / ENGINE_FILE, ROOT / ENGINE_FILE):
        if local.exists():
            return str(local)
    return None if FROZEN else shutil.which("auto-editor")


def load_engine():
    global ENGINE, ENGINE_VERSION
    ENGINE = find_engine()
    ENGINE_VERSION = subprocess.run([ENGINE, "--version"], capture_output=True, text=True,
                                    creationflags=NO_WINDOW).stdout.strip() if ENGINE else ""


load_engine()


def clean(text):
    lines = ANSI.sub("", text).replace("\r", "\n").split("\n")
    return "\n".join(ln.strip() for ln in lines if ln.strip())


def explain(text):
    text = clean(text)
    if "No audio stream" in text:
        return "This file has no audio. Set the method to “Parts with motion” or “Everything”."
    if "Timeline is empty" in text:
        return "These settings leave nothing in the video. Lower the threshold or select a range to keep."
    if "must provide a license key" in text:
        what = "“Overlay a file” (add)" if "`add`" in text else "This"
        return f"{what} needs an auto-editor license. Choose your license file under Output > Advanced."
    if "subtitle stream" in text and "does not exist" in text:
        return "This video has no subtitles. Transcribe it in the Subtitles tab, or put an .srt with the same name next to it."
    errors = [ln for ln in text.split("\n") if ln.startswith("Error!")]
    return errors[-1] if errors else (text[-600:] or "auto-editor failed without an error message.")


def engine_env(s=None):
    env = dict(os.environ)
    if s and s.get("license"):
        env["AE_PRIVATE_LK"] = "@" + s["license"]
    return env


def engine(*args, env=None):
    if not ENGINE:
        raise UserError("Download auto-editor first.")
    p = subprocess.run([ENGINE, *args], capture_output=True, stdin=subprocess.DEVNULL,
                       creationflags=NO_WINDOW, env=env)
    out = p.stdout.decode("utf-8", "replace")
    if p.returncode:
        text = p.stderr.decode("utf-8", "replace") + "\n" + out
        raise (EmptyTimeline if "Timeline is empty" in text else UserError)(explain(text))
    return out


# --- Açık dosyalar ---------------------------------------------------------

files = {}
files_lock = threading.Lock()


def edits_file(path):
    """Named after the video's content, so edits survive moving or renaming the video."""
    size = path.stat().st_size
    digest = hashlib.sha256(str(size).encode())
    with open(path, "rb") as fh:
        digest.update(fh.read(1 << 16))
        fh.seek(max(0, size - (1 << 16)))
        digest.update(fh.read())
    return EDITS / f"{digest.hexdigest()[:32]}.json"


def load_edits(path):
    try:
        return json.loads(edits_file(path).read_text("utf-8"))["manual"]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def save_edits(f, manual):
    f["manual"] = manual
    target = edits_file(Path(f["path"]))
    if not manual:
        target.unlink(missing_ok=True)
        return
    EDITS.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    part.write_text(json.dumps({"name": f["name"], "manual": manual}, ensure_ascii=False), "utf-8")
    part.replace(target)


def open_file(path):
    p = Path(path).resolve()
    if not p.is_file():
        raise UserError(f"File not found: {p}")
    with files_lock:
        for f in files.values():
            if f["path"] == str(p):
                return f
    if p.suffix.lower() in TIMELINE_INPUT:
        f = {"id": secrets.token_hex(6), "path": str(p), "name": p.name, "dir": str(p.parent), "kind": "timeline",
             "tb": "30/1", "duration": 0, "video": None, "audio": 0, "manual": [], "lock": threading.Lock()}
        with files_lock:
            files[f["id"]] = f
        return f
    info = next(iter(json.loads(engine("info", str(p), "--json")).values()))
    if info.get("type") != "media":
        raise UserError(f"{p.name} isn’t a video or audio file.")
    video = (info.get("video") or [None])[0]
    f = {
        "id": secrets.token_hex(6),
        "kind": "media",
        "path": str(p),
        "name": p.name,
        "dir": str(p.parent),
        "tb": info.get("recommendedTimebase") or "30/1",
        "duration": info["container"]["duration"],
        "video": video and {"w": video["resolution"][0], "h": video["resolution"][1],
                            "codec": video["codec"], "bitrate": video.get("bitrate") or 0},
        "audio": len(info.get("audio") or []),
        "manual": load_edits(p),
        "lock": threading.Lock(),
    }
    with files_lock:
        files[f["id"]] = f
    return f


def public(f):
    return {k: v for k, v in f.items() if k != "lock"}


def get_file(fid):
    try:
        return files[fid]
    except KeyError:
        raise UserError("That file is no longer open. Add it again.") from None


def sidecar(f):
    for ext in SUBS:
        if (p := Path(f["path"]).with_suffix(ext)).is_file():
            return p
    return None


def cues(f):
    """Videonun kendi altyazısı, yoksa yanındaki aynı adlı .srt/.ass."""
    def read(path):
        streams = next(iter(json.loads(engine("subdump", "--json", str(path))).values()), [])
        return streams[0]["cues"] if streams else []
    if f["kind"] != "media":
        return {"cues": [], "source": ""}
    if found := read(f["path"]):
        return {"cues": found, "source": "the video’s own subtitles"}
    side = sidecar(f)
    return {"cues": read(side) if side else [], "source": side.name if side else ""}


def parse_levels(out):
    values = []
    for ln in out.split("\n"):
        try:
            values.append(round(float(ln), 4))
        except ValueError:
            pass
    return values


def levels(f, method):
    with f["lock"]:
        out = engine("levels", f["path"], "--edit", method, "-tb", f["tb"])
    return parse_levels(out)


# --- Ayarlar -> komut satırı -----------------------------------------------

def num(value, lo, hi):
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise UserError(f"Not a number: {value}") from None
    if not lo <= v <= hi:
        raise UserError(f"{v:g} is out of range. Use {lo:g} to {hi:g}.")
    return f"{v:.4f}".rstrip("0").rstrip(".")


def chain(fx):
    """Arayüzdeki efekt satırlarını auto-editor eylem zincirine çevirir."""
    parts = []
    for item in fx or []:
        name, args = str(item["name"]), [str(a).strip() for a in item.get("args") or []]
        if name == "raw":
            parts += args[:1] if args and args[0] else []
            continue
        if name == "text":
            args[0] = re.sub(r"([\\,:])", r"\\\1", args[0])
        elif any("," in a for a in args):
            raise UserError(f"{name}: values can’t contain commas. Use a dot for decimals.")
        while args and not args[-1]:
            args.pop()
        # başta ya da ortada boş kalan anahtar=değer alanları atlanır
        parts.append(":".join([name, *(a for a in args if a)]))
    return parts


def word_expr(s):
    words = [w.strip() for w in str(s.get("words") or "").split(",") if w.strip()]
    if not words:
        raise UserError("Enter at least one word.")
    if any('"' in w or "\\" in w for w in words):
        raise UserError("Words can’t contain quotes or backslashes.")
    return " ".join(f'word:value="{w}"' for w in words)


def spoken_form(text):
    """For comparing words: ignores case (Turkish i's included), punctuation and how long "umm" is."""
    text = "".join(c for c in text.replace("İ", "i").replace("I", "i").lower().replace("ı", "i") if c.isalnum())
    return re.sub(r"(.)\1{2,}", r"\1\1", text)


FILLERS = {
    "tr": "yani, şey, işte, hani, aslında, falan, filan, böyle, ıı, ee, hmm, ne bileyim, nasıl desem, tamam mı",
    "en": "um, umm, uh, uhh, er, hmm, like, basically, actually, literally, you know, i mean, sort of, kind of",
    "de": "äh, ähm, hm, halt, quasi, sozusagen, eigentlich, irgendwie",
    "fr": "euh, bah, ben, genre, en fait, du coup, tu vois",
    "es": "eh, em, este, pues, bueno, o sea, digamos, es decir",
}
COMMON = {  # to tell which of these languages a transcript is in
    "tr": "ve bir bu için de da çok ne ama gibi", "en": "the and to of is you that it we in",
    "de": "und der die das ist nicht ich ein wir zu", "fr": "le la et les est je que pas une on",
    "es": "el que los y es en una por no se",
}


def spoken_words(f):
    """The transcript's words with their times; needs one word per line."""
    found = [c for c in cues(f)["cues"] if c["text"].strip()]
    if not found:
        raise UserError("This video has no subtitles. Transcribe it in the Subtitles tab first.")
    if sum(len(c["text"].split()) > 1 for c in found) > len(found) / 5:
        raise UserError("Cutting words needs one word per line. Turn that on in the Subtitles tab and transcribe again.")
    return found, [spoken_form(c["text"]) for c in found]


def fillers(f):
    """Filler words said in this video and how often, most frequent first."""
    said = spoken_words(f)[1]
    language = max(COMMON, key=lambda code: sum(said.count(spoken_form(w)) for w in COMMON[code].split()))
    counts = []
    for word in FILLERS[language].split(", "):
        phrase = [spoken_form(w) for w in word.split()]
        n = sum(said[i:i + len(phrase)] == phrase for i in range(len(said)))
        if n:
            counts.append({"word": word, "count": n})
    return sorted(counts, key=lambda c: -c["count"])


def word_cuts(f, s, manual):
    """Exact ranges of the words to cut. Going through --edit instead would let --margin
    pad the neighbours over a short word, leaving it in."""
    phrases = [[spoken_form(w) for w in p.split()] for p in str(s.get("words") or "").split(",") if p.strip()]
    if not phrases:
        raise UserError("Enter at least one word.")
    found, said = spoken_words(f)
    top, _, bottom = f["tb"].partition("/")
    fps = int(top) / int(bottom or 1)
    kept = [(int(m["start"]), int(m["end"])) for m in manual if m["kind"] == "keep"]
    ranges = []
    for i in range(len(said)):
        for p in phrases:
            if said[i:i + len(p)] == p:
                a, b = round(found[i]["start"] * fps), round(found[i + len(p) - 1]["end"] * fps)
                if b > a and not any(a < end and b > start for start, end in kept):
                    ranges.append(f"{a},{b}")
    return ranges


def edit_expr(s):
    stream = str(s.get("stream") or "all")
    if stream != "all" and not stream.isdigit():
        raise UserError("Invalid audio track.")
    audio = f"audio:threshold={num(s['threshold'], 0, 100)}%,stream={stream}"
    motion = f"motion:threshold={num(s['motion'], 0, 100)}%"
    method = s["method"]
    # Altyazı yöntemleri son satırda biter. "and" ifadeyi en kısa parçaya kırpıp videonun
    # sonunu atar; "or" en uzununa tamamlar. Bu yüzden her şey (not (or ...)) ile kurulur.
    if method == "wordkeep":
        return f"(or {word_expr(s)} (not 1))"
    if method == "wordcut":
        return audio  # the words themselves are cut by word_cuts
    if method == "subtitle":
        return '(or subtitle:pattern="" (not 1))'
    if method == "custom":
        if not str(s.get("expr") or "").strip():
            raise UserError("Enter an --edit expression, such as audio:-24dB")
        return s["expr"].strip()
    return {"audio": audio, "motion": motion, "both": f"(or {audio} {motion})",
            "black": f"(not blackdetect:{num(s['black'], 0, 100)}%)", "all": "1", "none": "0"}[method]


def base_action(kind, speed, tape):
    if kind == "speed":
        return ("varispeed:" if tape else "speed:") + num(speed, 0.2, 100)
    return "cut" if kind == "cut" else "nil"


def edit_args(f, s, manual):
    args = ["--edit", edit_expr(s),
            "--margin", f"{num(s['before'], -30, 30)}s,{num(s['after'], -30, 30)}s",
            "--smooth", f"{num(s['mincut'], 0, 60)}s,{num(s['minclip'], 0, 60)}s"]
    silent = base_action(s["silent"], s["silentSpeed"], s.get("tape"))
    active = base_action(s["active"], s["activeSpeed"], s.get("tape"))
    if silent != "cut":
        silent = ",".join([silent, *chain(s.get("fxSilent"))])
    kept = active if active != "cut" else "nil"  # elle korunan yer asla kesilmez
    kept_fx = ",".join([kept, *chain(s.get("fxActive"))])
    if active != "cut":
        active = kept_fx
    if silent != "cut":
        args += ["--when-silent", silent]
    if active != "nil":
        args += ["--when-normal", active]
    for n, rule in enumerate(s.get("rules") or [], 2):
        expr = str(rule.get("expr") or "").strip()
        fx = chain(rule.get("fx"))
        if expr and fx:
            args += [f"--edit:{n}", expr, f"--when:{n}", ",".join(fx)]
    # The last action on a frame wins, so words are cut after effects are placed
    for m in [m for m in manual if m["kind"] == "fx"]:
        args += ["--set-action", ",".join([kept, *chain(m.get("fx"))]) + f",{int(m['start'])},{int(m['end'])}"]
    if s["method"] == "wordcut":
        for rng in word_cuts(f, s, manual):
            args += ["--cut-out", rng]
    for m in [m for m in manual if m["kind"] != "fx"]:
        rng = f"{int(m['start'])},{int(m['end'])}"
        if m["kind"] == "cut":
            args += ["--cut-out", rng]
        elif kept_fx != "nil":
            args += ["--set-action", f"{kept_fx},{rng}"]
        else:
            args += ["--add-in", rng]
    if s.get("transition"):
        if not re.fullmatch(r"[a-z0-9-]+", s["transition"]):
            raise UserError("Invalid transition type.")
        args += ["--transition",
                 f"{s['transition']}:{num(s['transDur'], 0.03, 10)}sec:{num(s['transMin'], 0, 60)}sec"]
    return args


def analyze(f, s, manual):
    if not f["audio"] and s["method"] in ("audio", "wordcut"):
        raise UserError(explain("No audio stream"))
    args = edit_args(f, s, manual)
    top, _, bottom = f["tb"].partition("/")
    total = round(f["duration"] * int(top) / int(bottom or 1))
    fd, tmp = tempfile.mkstemp(suffix=".v1")
    os.close(fd)
    try:
        with f["lock"]:
            engine(f["path"], *args, "-tb", f["tb"], "--export", "v1", "-o", tmp, "--progress", "none",
                   env=engine_env(s))
        chunks = json.loads(Path(tmp).read_text("utf-8"))["chunks"]
    except EmptyTimeline:
        return [[0, total, CUT]]
    finally:
        os.unlink(tmp)
    # Motorun hiç kapsamadığı son bölüm çıktıda yok demektir; kesik olarak göster
    if chunks and total - chunks[-1][1] > 2:
        chunks.append([chunks[-1][1], total, CUT])
    return chunks


def unique(path):
    path, n = Path(path), 2
    base = path
    # auto-editor altyazılı videonun yanına aynı adlı .srt de yazar; onu da ezmeyelim
    while path.exists() or path.with_suffix(".srt").exists():
        path = base.with_name(f"{base.stem} ({n}){base.suffix}")
        n += 1
    return path


def export_plan(f, s):
    """(argümanlar, istenen çıktı yolu) döndürür; henüz dosya oluşturmaz."""
    src = Path(f["path"])
    outdir = Path(s["outdir"]) if s.get("outdir") else src.parent
    kind, args = s["export"], []
    video_ext = src.suffix.lower() if src.suffix.lower() in (".mp4", ".mov", ".mkv") else ".mp4"
    if kind in TIMELINES:
        name = str(s.get("tlname") or "").strip()
        attr = ':name="' + name.replace('"', "") + '"' if name and kind in NAMED else ""
        if s.get("fps"):
            args += ["-r", num(s["fps"], 1, 1000)]
        return ["--export", kind + attr, *args], outdir / f"{src.stem}_cut{TIMELINES[kind]}"
    timeline = f["kind"] == "timeline"
    if kind in ("mp3", "wav"):
        if not f["audio"] and not timeline:
            raise UserError("This file has no audio to export.")
        args.append("-vn")
        target = outdir / f"{src.stem}_cut.{kind}"
    elif kind in ("video", "clips"):
        if not f["video"] and not timeline:
            args.append("-vn")
            video_ext = src.suffix.lower() if src.suffix.lower() in (".mp3", ".wav", ".m4a", ".flac") else ".mp3"
        else:
            if s["codec"] in CODECS:
                args += ["-c:v", CODECS[s["codec"]]]
            if s["quality"] == "crf":
                args += ["-crf", num(s["crf"], 0, 63)]
            elif not timeline:
                factor = {"high": 1.6, "small": 0.5}.get(s["quality"])
                if factor is None and s["codec"] in CODECS:
                    factor = 1
                if factor and f["video"]["bitrate"]:
                    args += ["-b:v", f"{int(f['video']['bitrate'] * factor / 1000)}k"]
            if s.get("preset") and "nvenc" not in s["codec"]:
                args += ["-preset", s["preset"]]
            if float(s.get("scale") or 1) != 1:
                args += ["--scale", num(s["scale"], 0.05, 4)]
            if s.get("resolution"):
                if not re.fullmatch(r"\d{2,5},\d{2,5}", s["resolution"]):
                    raise UserError("Write the resolution like 1080,1920.")
                args += ["-res", s["resolution"]]
            if s.get("fps"):
                args += ["-r", num(s["fps"], 1, 1000)]
            if s.get("bg") and s["bg"] != "#000000":
                args += ["-bg", s["bg"]]
        if kind == "clips":
            args += ["--export", "clip-sequence"]
            target = outdir / f"{src.stem}_clips"
        else:
            target = outdir / f"{src.stem}_cut{video_ext}"
    else:
        raise UserError("Unknown export type.")
    has_audio = f["audio"] or timeline
    if has_audio and s.get("normalize") == "ebu":
        args += ["--audio-normalize", f"ebu:i={num(s['lufs'], -70, 5)}"]
    elif has_audio and s.get("normalize") == "peak":
        args += ["--audio-normalize", f"peak:{num(s['peak'], -99, 0)}"]
    if f["audio"] > 1 and s.get("mix"):
        args.append("--mix-audio-streams")
    if has_audio and s.get("audioBitrate") and kind != "wav":
        args += ["-b:a", f"{int(num(s['audioBitrate'], 16, 1000))}k"]
    return args, target


def extra_args(s):
    try:
        # posix=False: Windows yollarındaki ters bölüler korunur
        return [a[1:-1] if len(a) > 1 and a[0] == a[-1] and a[0] in "\"'" else a
                for a in shlex.split(s.get("extra") or "", posix=False)]
    except ValueError:
        raise UserError("The extra options have an unclosed quote.") from None


def job_args(f, s, manual):
    # Zaman çizelgesi dosyası zaten kurgulanmıştır; yeniden kesilmez
    return [] if f["kind"] == "timeline" else edit_args(f, s, manual)


def command_text(f, s, manual):
    args, target = export_plan(f, s)
    if s["export"] == "clips":
        target = target / (Path(f["path"]).stem + ".mp4")
    parts = [f["path"], *job_args(f, s, manual), *args, *extra_args(s), "-o", str(target)]
    quote = lambda a: a if re.fullmatch(r"[\w\-.:/\\=+]+", a) else "'" + a.replace("'", "''").replace('"', '\\"') + "'"
    return ".\\auto-editor.exe " + " ".join(quote(a) for a in parts)


# --- Dışa aktarma kuyruğu --------------------------------------------------

jobs = {}
pending = queue.Queue()
procs = {}


def job_public(j):
    return {k: j[k] for k in ("id", "file", "name", "kind", "state", "progress", "eta", "output", "error")}


def worker():
    while True:
        j = pending.get()
        if j["state"] == "waiting":
            try:
                run_job(j)
            except UserError as e:
                j.update(state="error", error=str(e))
            except Exception as e:  # kuyruk tek bir iş yüzünden durmasın
                j.update(state="error", error=f"Unexpected error: {e}")


def model_status():
    return {"models": [{"name": n, "label": label, "size": size, "installed": (MODELS / n).is_file()}
                       for n, (label, size, _) in MODEL_LIST.items()]}


def download_source(name):
    """Where a download comes from and goes to: url, bytes, sha256, folder."""
    if name == ENGINE_FILE:
        return *ENGINE_DOWNLOAD, DATA
    if name in MODEL_LIST:
        return MODEL_URL + name, *MODEL_LIST[name][1:], MODELS
    raise UserError("Unknown download.")


def start_download(name):
    _, size, _, folder = download_source(name)
    if (folder / name).is_file():
        raise UserError("That is already downloaded.")
    if any(j["kind"] == "download" and j["name"] == name and j["state"] == "running" for j in list(jobs.values())):
        raise UserError("That is already downloading.")
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(folder).free < size + 200_000_000:
        raise UserError(f"Not enough disk space. This download needs {size / 1e6:.0f} MB.")
    j = new_job(None, name, "download", None)
    j["state"] = "running"
    jobs[j["id"]] = j
    # Runs beside the export queue, so a long download never holds up an export
    threading.Thread(target=run_download, args=(j,), daemon=True).start()


def run_download(j):
    url, size, digest, folder = download_source(j["name"])
    final = folder / j["name"]
    part = final.with_name(final.name + ".part")
    try:
        done, sha, start = 0, hashlib.sha256(), time.time()
        request = urllib.request.Request(url, headers={"User-Agent": "auto-editor-ui"})
        with urllib.request.urlopen(request, timeout=30) as r, open(part, "wb") as out:
            while not j["cancel"] and (data := r.read(1 << 18)):
                out.write(data)
                sha.update(data)
                done += len(data)
                j.update(progress=min(done / size, 1),
                         eta=(size - done) * (time.time() - start) / done)
        if j["cancel"]:
            j.update(state="cancelled")
        elif done != size or sha.hexdigest() != digest:
            j.update(state="error", error="The download was incomplete or damaged. Try again.")
        else:
            part.replace(final)
            if j["name"] == ENGINE_FILE:
                load_engine()
            j.update(state="done", progress=1, output=str(final))
    except OSError as e:  # URLError and timeouts included
        j.update(state="error", error=f"The download failed: {e}. Check your connection and try again.")
    finally:
        part.unlink(missing_ok=True)


def model_path(value):
    """A name from MODEL_LIST means a downloaded model; anything else is the user's own file."""
    path = MODELS / value if value in MODEL_LIST else Path(value)
    if not value or not path.is_file():
        raise UserError("Download a speech model first, or choose your own model file.")
    return str(path)


LEVEL_RATE = 50  # loudness samples per second used while transcribing


def transcribed_until(srt):
    """Seconds of speech already written to an unfinished .srt."""
    try:
        with open(srt, "rb") as fh:
            fh.seek(max(0, os.path.getsize(srt) - 4096))
            times = re.findall(rb"--> (\d+):(\d+):(\d+)[,.](\d+)", fh.read())
    except OSError:
        return 0
    if not times:
        return 0
    h, m, s, ms = map(int, times[-1])
    return h * 3600 + m * 60 + s + ms / 1000


def follow_transcript(j, p, srt, duration):
    # Whisper reports no progress, but writes each part of about 30 s as it finishes
    start, seen = time.time(), 0
    while p.poll() is None:
        done = transcribed_until(srt)
        if done > seen and duration:
            seen = done
            share = min(done / duration, 0.99)
            j.update(progress=share, eta=(time.time() - start) * (1 - share) / share)
        elif j["eta"]:
            j["eta"] = max(1, j["eta"] - 1)
        time.sleep(1)


def transcribe_plan(f, w):
    model = model_path(str(w.get("model") or ""))
    target = Path(f["path"]).with_suffix(".srt")
    args = ["whisper", f["path"], model, "--format", "srt", "--threads", str(max(1, (os.cpu_count() or 4) - 1))]
    if "parakeet" not in Path(model).name.lower():
        args += ["--language", w.get("language") or "auto"]
        if w.get("translate"):
            args.append("--translate")
        if w.get("prompt"):
            args += ["--prompt", w["prompt"]]
    if w.get("split"):
        args.append("--split-words")
    return args, target


def run_job(j):
    f, s = j["_file"], j["_settings"]
    if not ENGINE:
        raise UserError("auto-editor.exe wasn’t found.")
    replace = None
    if j["kind"] == "transcribe":
        args, final = transcribe_plan(f, s)
        if final.exists():
            # Eski altyazı, yenisi başarıyla bitene kadar yerinde kalır; sonra yedeklenir
            replace = final
        target = out = unique(final.with_name(final.stem + ".new.srt"))
        j.update(state="running")
        with f["lock"]:
            loudness = parse_levels(engine("levels", f["path"], "--edit", "audio", "-tb", str(LEVEL_RATE)))
        # Whisper skips anything quieter than this, so a quiet recording needs a lower limit
        cmd = [ENGINE, *args, "--threshold", f"{speech_threshold(loudness):.4f}", "-o", str(out)]
    else:
        args, target = export_plan(f, s)
        if s.get("outdir") and not Path(s["outdir"]).is_dir():
            raise UserError(f"Output folder not found: {s['outdir']}")
        target = unique(target)
        out = target
        tb = [] if f["kind"] == "timeline" or "-r" in args else ["-tb", f["tb"]]
        cmd = [ENGINE, f["path"], *job_args(f, s, j["_manual"]), *tb, *args, *extra_args(s),
               "--progress", "machine", "--no-open"]
        if s["export"] == "clips":
            target.mkdir()
            src = Path(f["path"])
            out = target / (src.stem + (".mp4" if f["kind"] == "timeline" else src.suffix if f["video"] else ".mp3"))
        cmd += ["-o", str(out)]
    j.update(state="running")
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=NO_WINDOW, env=engine_env(s), cwd=f["dir"])
    procs[j["id"]] = p
    if j["cancel"]:
        p.kill()
    if j["kind"] == "transcribe":
        threading.Thread(target=follow_transcript, args=(j, p, out, f["duration"]), daemon=True).start()
    tail = b""
    while chunk := p.stdout.read1(4096):
        tail = (tail + chunk)[-8000:]
        found = re.findall(rb"~([\d.]+)~([\d.]+)~([\d.]+)", tail)
        if found:
            cur, total, eta = map(float, found[-1])
            j.update(progress=min(cur / total, 1) if total else 0, eta=eta)
    code = p.wait()
    procs.pop(j["id"], None)
    if j["cancel"] or code:
        # yalnızca bu işin oluşturduğu yarım çıktı silinir (ad baştan benzersiz seçildi)
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
        else:
            target.unlink(missing_ok=True)
        if j["cancel"]:
            j.update(state="cancelled")
        else:
            j.update(state="error", error=explain(tail.decode("utf-8", "replace")))
    elif not target.exists():
        j.update(state="error", error="auto-editor finished but the output file is missing.")
    else:
        if j["kind"] == "transcribe":
            try:
                correct_times(target, loudness, s.get("split"))
            except UserError:
                target.unlink(missing_ok=True)
                raise
            if replace:
                replace.rename(unique(replace.with_name(replace.stem + ".backup.srt")))
            target = target.rename(Path(f["path"]).with_suffix(".srt"))
        j.update(state="done", progress=1, output=str(target))


def new_job(f, name, kind, settings, manual=()):
    return {"id": secrets.token_hex(6), "file": f and f["id"], "name": name, "kind": kind, "state": "waiting",
            "progress": 0, "eta": None, "output": None, "error": None, "cancel": False,
            "_file": f, "_settings": settings, "_manual": manual}


def srt_time(t):
    ms = round(t * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def correct_times(srt, loudness, words):
    """Rewrites a finished transcript with times that match the audio."""
    streams = next(iter(json.loads(engine("subdump", "--json", str(srt))).values()), [])
    found = [c for c in (streams[0]["cues"] if streams else []) if c["text"].strip()]
    if not found:
        raise UserError("No speech was found in this file.")
    found = (fit_words if words else trim_cues)(found, loudness, LEVEL_RATE)
    srt.write_text("\n".join(f"{n}\n{srt_time(c['start'])} --> {srt_time(c['end'])}\n{c['text']}\n"
                             for n, c in enumerate(found, 1)), "utf-8")


def add_job(f, kind, settings, manual=()):
    j = new_job(f, f["name"], kind, settings, manual)
    jobs[j["id"]] = j
    pending.put(j)


def sample(f, s, manual, at):
    """Bulunulan yerden 10 saniyelik deneme: gerisini keserek aynı ayarlarla işler."""
    if f["kind"] != "media" or not f["video"]:
        raise UserError("Samples only work with videos.")
    top, _, bottom = f["tb"].partition("/")
    fps = int(top) / int(bottom or 1)
    total = round(f["duration"] * fps) + 2
    a = max(0, min(int(float(at) * fps), total - round(10 * fps)))
    b = min(total, a + round(10 * fps))
    clipped = [{**m, "start": max(a, int(m["start"])), "end": min(b, int(m["end"]))} for m in manual
               if int(m["start"]) < b and int(m["end"]) > a]
    if a:
        clipped.append({"kind": "cut", "start": 0, "end": a})
    if b < total:
        clipped.append({"kind": "cut", "start": b, "end": total})
    SAMPLE_DIR.mkdir(exist_ok=True)
    add_job(f, "sample", {**s, "export": "video", "outdir": str(SAMPLE_DIR), "extra": s.get("extra")}, clipped)


mic = {"proc": None}


def record_mic():
    """Kaydı auto-editor'ün kendi penceresinde yapar; Ctrl+C ile biter, dosya listeye eklenir."""
    if mic["proc"] and mic["proc"].poll() is None:
        raise UserError("A recording is already running. Press Ctrl+C in its window to stop it.")
    folder = Path.home() / "Music"
    folder = folder if folder.is_dir() else ROOT
    out = unique(folder / time.strftime("recording_%Y-%m-%d_%H-%M.wav"))
    mic["proc"] = subprocess.Popen([ENGINE, ":mic", "--edit", "1", "--no-open", "-o", str(out)],
                                   creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    mic["proc"].wait()
    if not out.exists():
        raise UserError("Nothing was recorded. Check that a microphone is connected and allowed in Windows privacy settings.")
    return str(out)


# --- Windows pencereleri ---------------------------------------------------

def show_picker(kind, result):
    """Runs in its own process (see pick) and writes the chosen path as JSON."""
    import ctypes
    import tkinter as tk
    from tkinter import filedialog
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    r = tk.Tk()
    r.withdraw()
    r.attributes("-topmost", True)
    if kind == "model":
        out = filedialog.askopenfilename(parent=r, title="Choose a speech model", filetypes=[("ggml model", "*.bin")])
    elif kind == "license":
        out = filedialog.askopenfilename(parent=r, title="Choose your auto-editor license file")
    elif kind == "dir":
        out = filedialog.askdirectory(parent=r, title="Choose the output folder")
    else:
        out = list(filedialog.askopenfilenames(parent=r, title="Choose video or audio",
                                               filetypes=[("Video and audio", MEDIA_EXT), ("All files", "*.*")]))
    Path(result).write_text(json.dumps(out), "utf-8")


def pick(kind):
    # The .exe has no Python to call, so it starts itself. A windowed program has
    # no output either, hence the file.
    me = [sys.executable] if FROZEN else [sys.executable, str(ROOT / "app.py")]
    with tempfile.TemporaryDirectory() as tmp:
        result = Path(tmp) / "picked.json"
        subprocess.run([*me, "--pick", kind, str(result)], creationflags=NO_WINDOW)
        if not result.exists():
            raise UserError("The file picker couldn’t be opened.")
        return json.loads(result.read_text("utf-8"))


# A browser tells a page the name of a dropped file but not its folder. The file is still
# selected in the Explorer window it was dragged from, so Windows can tell.
EXPLORER = """
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$selected = @(); $folders = @()
foreach ($w in (New-Object -ComObject Shell.Application).Windows()) {
  try { $folders += $w.Document.Folder.Self.Path; foreach ($i in $w.Document.SelectedItems()) { $selected += $i.Path } } catch {}
}
$known = 'Desktop', 'MyVideos', 'MyDocuments', 'MyMusic' | ForEach-Object { [Environment]::GetFolderPath($_) }
$known += (New-Object -ComObject Shell.Application).Namespace('shell:Downloads').Self.Path
ConvertTo-Json -Compress @{ selected = @($selected); folders = @($folders); known = @($known) }
"""


def explorer():
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                            base64.b64encode(EXPLORER.encode("utf-16-le")).decode()],
                           capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=15)
        return json.loads(p.stdout.decode("utf-8"))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {"selected": [], "folders": [], "known": []}


def find_dropped(items):
    """Paths of the dropped files, and the names of those that weren't found."""
    def same(path, item):
        try:
            st = os.stat(path)
        except (OSError, ValueError):
            return False
        return (os.path.basename(path) == item["name"] and st.st_size == item["size"]
                and abs(st.st_mtime * 1000 - item["modified"]) < 2000)

    def candidates(item):
        yield from (p for p in places["selected"] if p)
        for folder in [f["dir"] for f in list(files.values())] + [p for p in places["folders"] if p]:
            yield os.path.join(folder, item["name"])
        deadline = time.time() + 3
        for top in filter(None, places["known"]):
            for folder, below, names in os.walk(top):
                if item["name"] in names:
                    yield os.path.join(folder, item["name"])
                if time.time() > deadline:
                    return
                if folder.count(os.sep) - top.count(os.sep) >= 3:
                    below.clear()

    places = explorer()
    paths, missing = [], []
    for item in items:
        found = next((p for p in candidates(item) if same(p, item)), None)
        paths.append(found) if found else missing.append(item["name"])
    return paths, missing


# --- HTTP ------------------------------------------------------------------

def newer_release():
    """The latest release if it is newer than this one. Sends nothing about the user."""
    request = urllib.request.Request(LATEST, headers={"User-Agent": "auto-editor-ui"})
    try:
        with urllib.request.urlopen(request, timeout=8) as r:
            latest = json.load(r)["tag_name"].removeprefix("v")
        number = lambda v: tuple(int(x) for x in v.split("."))
        return latest if number(latest) > number(VERSION) else ""
    except (OSError, ValueError, KeyError):
        return ""  # being offline is no reason to bother anyone


clients = 0
waiting_files = []  # given at start, before the engine was downloaded
clients_lock = threading.Lock()
last_seen = time.time()


def api(route, d):
    if route == "pick":
        return {"paths": pick("files")}
    if route == "pickdir":
        return {"dir": str(Path(p)) if (p := pick("dir")) else ""}
    if route == "pickone" and d["kind"] in ("model", "license"):
        return {"path": str(Path(p)) if (p := pick(d["kind"])) else ""}
    if route == "mic":
        return {"path": record_mic()}
    if route == "dropped":
        paths, missing = find_dropped(d["files"])
        return {"paths": paths, "missing": missing}
    if route == "fillers":
        return {"fillers": fillers(get_file(d["id"]))}
    if route == "edits":
        save_edits(get_file(d["id"]), d["manual"])
        return {}
    if route == "newer":
        return {"version": newer_release()}
    if route == "cues":
        return cues(get_file(d["id"]))
    if route == "models":
        return model_status()
    if route == "download":
        start_download(d["name"])
        return {}
    if route == "engine":
        return {"engine": ENGINE_VERSION}
    if route == "deletemodel" and d["name"] in MODEL_LIST:
        (MODELS / d["name"]).unlink(missing_ok=True)
        return model_status()
    if route == "transcribe":
        f = get_file(d["id"])
        transcribe_plan(f, d["whisper"])
        add_job(f, "transcribe", d["whisper"])
        return {}
    if route == "sample":
        sample(get_file(d["id"]), d["settings"], d["manual"], d["at"])
        return {}
    if route == "clearcache":
        engine("cache", "clear")
        return {}
    if route == "open":
        opened, errors = [], []
        for path in d["paths"]:
            try:
                opened.append(public(open_file(path)))
            except UserError as e:
                errors.append(str(e))
        return {"files": opened, "errors": errors}
    if route == "levels":
        return {"levels": levels(get_file(d["id"]), "motion" if d["method"] == "motion" else "audio")}
    if route == "analyze":
        f = get_file(d["id"])
        return {"chunks": analyze(f, d["settings"], d["manual"])}
    if route == "command":
        return {"command": command_text(get_file(d["id"]), d["settings"], d["manual"])}
    if route == "settings":
        DATA.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(d["settings"], ensure_ascii=False, indent=2), "utf-8")
        return {}
    if route == "export":
        for item in d["items"]:
            add_job(get_file(item["id"]), "export", d["settings"], item["manual"])
        return {}
    if route == "cancel":
        j = jobs.get(d["job"])
        if j and j["state"] in ("waiting", "running"):
            j["cancel"] = True
            if j["state"] == "waiting":
                j["state"] = "cancelled"
            elif p := procs.get(j["id"]):
                p.kill()
        return {}
    if route in ("reveal", "play"):
        j = jobs.get(d["job"])
        if not j or not j["output"] or not Path(j["output"]).exists():
            raise UserError("The output file is no longer there.")
        if route == "play":
            os.startfile(j["output"])
        else:
            subprocess.Popen(f'explorer /select,"{j["output"]}"')
        return {}
    raise UserError("Unknown request.")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, code, obj):
        self.send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def allowed(self, token):
        # Başka bir web sayfasının bu sunucuya komut göndermesini engeller
        host = (self.headers.get("Host") or "").split(":")[0]
        if host in ("127.0.0.1", "localhost") and secrets.compare_digest(token or "", TOKEN):
            return True
        self.close_connection = True
        self.send_json(403, {"error": "Not allowed. Open the app again."})
        return False

    def do_POST(self):
        if not self.allowed(self.headers.get("X-Token")):
            return
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            result = api(self.path.removeprefix("/api/"), json.loads(body or b"{}"))
            self.send_json(200, result)
        except UserError as e:
            self.send_json(400, {"error": str(e)})
        except ConnectionError:
            pass
        except Exception as e:
            self.send_json(500, {"error": f"Unexpected error: {type(e).__name__}: {e}"})

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/":
                host = (self.headers.get("Host") or "").split(":")[0]
                if host not in ("127.0.0.1", "localhost"):
                    return self.send_json(403, {"error": "Not allowed."})
                try:
                    saved = json.loads(SETTINGS.read_text("utf-8"))
                except (OSError, ValueError):
                    saved = {}
                boot = {"token": TOKEN, "settings": saved, "files": [public(f) for f in list(files.values())],
                        "version": VERSION, "engine": ENGINE_VERSION, "engineSize": ENGINE_DOWNLOAD[1], "waiting": waiting_files}
                page = (UI / "index.html").read_text("utf-8")
                page = page.replace("/*BOOT*/null", json.dumps(boot).replace("<", "\\u003c"))
                self.send(200, page.encode(), "text/html; charset=utf-8")
            elif url.path in ("/app.js", "/style.css"):
                ctype = "text/javascript" if url.path.endswith("js") else "text/css"
                self.send(200, (UI / url.path[1:]).read_bytes(), ctype + "; charset=utf-8")
            elif url.path == "/events":
                if self.allowed(q.get("t")):
                    self.events()
            elif url.path == "/media":
                if self.allowed(q.get("t")):
                    self.media(q.get("id"))
            else:
                self.send_json(404, {"error": "Not found"})
        except ConnectionError:
            self.close_connection = True

    def events(self):
        """İş durumlarını akıtır; açık bağlantı aynı zamanda pencerenin açık olduğunu gösterir."""
        global clients, last_seen
        self.close_connection = True
        with clients_lock:
            clients += 1
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            sent, beat = None, 0
            while True:
                data = json.dumps([job_public(j) for j in list(jobs.values())], ensure_ascii=False)
                if data != sent:
                    self.wfile.write(f"data: {data}\n\n".encode())
                    sent = data
                elif time.time() - beat > 2:
                    self.wfile.write(b": .\n\n")
                    beat = time.time()
                time.sleep(0.25)
        finally:
            with clients_lock:
                clients -= 1
                last_seen = time.time()

    def media(self, fid):
        f = files.get(fid)
        if not f or not os.path.isfile(f["path"]):
            return self.send_json(404, {"error": "File not found"})
        size = os.path.getsize(f["path"])
        start, end, code = 0, size - 1, 200
        if m := re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or ""):
            if m[1]:
                start, end = int(m[1]), min(int(m[2] or size - 1), size - 1)
            elif m[2]:
                start = max(size - int(m[2]), 0)
            code = 206
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        self.send_response(code)
        self.send_header("Content-Type", mimetypes.guess_type(f["path"])[0] or "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        left = end - start + 1
        with open(f["path"], "rb") as fh:
            fh.seek(start)
            while left and (data := fh.read(min(1 << 18, left))):
                self.wfile.write(data)
                left -= len(data)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *_):
        pass  # kapanan video bağlantıları normaldir


def open_window(url):
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        for exe in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
            if base and os.path.isfile(path := os.path.join(base, exe)):
                subprocess.Popen([path, f"--app={url}", "--window-size=1360,860"])
                return
    webbrowser.open(url)


def main():
    global last_seen
    if sys.argv[1:2] == ["--pick"]:
        return show_picker(*sys.argv[2:4])
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    if ENGINE:
        for path in a.files:
            try:
                open_file(path)
            except UserError as e:
                print(e, file=sys.stderr or open(os.devnull, "w"))
    else:
        waiting_files.extend(a.files)
    server = Server(("127.0.0.1", a.port), Handler)
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"
    if a.no_browser:
        print(url, flush=True)
    else:
        open_window(url)
    last_seen = time.time() + 45  # pencerenin ilk açılışı için pay
    while True:
        time.sleep(1)
        busy = any(j["state"] in ("waiting", "running") for j in list(jobs.values()))
        if not a.no_browser and not clients and not busy and time.time() - last_seen > 12:
            return


if __name__ == "__main__":
    main()
