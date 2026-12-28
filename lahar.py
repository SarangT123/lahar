#!/usr/bin/env python3
"""lahar: synced lyrics in the terminal.

    lahar                  follow whatever is playing (MPRIS)
    lahar song name here search, play it, show lyrics

Needs: mpv, yt-dlp (to play), playerctl (to follow other players).
Nicer with: python-pillow (big lyrics), cava (real spectrum).
"""
import argparse, array, base64, codecs, colorsys, csv, functools, io, json, math, os, re, select, shutil, signal, socket, subprocess
import random, sys, tempfile, termios, threading, time, tty, unicodedata, zlib
import urllib.parse, urllib.request
from types import SimpleNamespace

import edit
import recommend

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # still works, just without big lyrics
    Image = ImageDraw = ImageFont = None

RESET, BOLD = "\x1b[0m", "\x1b[1m"
STAMP = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")


def parse_lrc(text):
    out = []
    for line in text.splitlines():
        stamps = STAMP.findall(line)
        words = STAMP.sub("", line).strip()
        out += [(int(m) * 60 + float(s), words) for m, s in stamps]
    return sorted(out, key=lambda x: x[0])


def clean(title):
    title = re.sub(r"[\(\[][^\)\]]*(official|video|audio|lyric|visuali[sz]er|remaster|4k|hd)[^\)\]]*[\)\]]",
                   "", title, flags=re.I)
    title = re.split(r"\s[|｜]\s", title)[0]
    return re.sub(r"\s+(ft|feat)\.?\s.*$", "", title, flags=re.I).strip()


def api(params):
    url = "https://lrclib.net/api/search?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "lahar/1.0"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


LENGTH = re.compile(r"\s*\[(\d+):([0-5]\d)\]$")  # "Artist - Title [3:45]"
OTHER_VERSION = ("live", "remix", "cover", "karaoke", "instrumental", "sped up", "slowed",
                 "reverb", "nightcore", "8d", "acoustic", "reaction", "1 hour", "loop")


CHOSEN = re.compile(r"\s*<([a-z]+://[^<>\s]+)>$")  # the video you picked in search


def show_song(line):
    return CHOSEN.sub("", line)


def split_song(line):
    """A queue or playlist line -> (what to play, length in seconds or 0)."""
    chosen = CHOSEN.search(line)
    name = show_song(line)
    m = LENGTH.search(name)
    name, length = (name[:m.start()], int(m[1]) * 60 + int(m[2])) if m else (name, 0)
    return (chosen[1] if chosen else name), length


def name_of(line):
    """The song's name, without its length or address."""
    return LENGTH.sub("", show_song(line))


def words(text):
    return set(re.findall(r"[^\s\-()\[\]|,.:;'\"!?&/]+", text.lower()))


def score(hit, query, length, rank):
    """How likely a search result is to be the plain recording of the song."""
    title, channel = (hit.get("title") or "").lower(), (hit.get("channel") or "").lower()
    wanted = words(query)
    points = 10 * len(wanted & words(f"{title} {channel}")) / max(1, len(wanted)) - rank / 2
    if channel.endswith(" - topic"):
        points += 4
    if "official audio" in title:
        points += 3
    if "music video" in title or "official video" in title:
        points -= 2
    for word in OTHER_VERSION:
        pattern = rf"\b{word}\b"
        if re.search(pattern, title):  # wanted only if you asked for it
            points += 8 if re.search(pattern, query.lower()) else -8
    if length and hit.get("duration"):
        gap = abs(hit["duration"] - length)
        points += 8 if gap <= 2 else -min(gap / 3, 10)
    return points


AUDIO = (".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wav", ".wma", ".aiff", ".webm")


def local_songs(path):
    """The music files at a path: the file itself, or everything under a folder."""
    path = os.path.expanduser(path.strip().strip("'\""))  # dragged-in paths are quoted
    if os.path.isfile(path):
        return [os.path.abspath(path)] if path.lower().endswith(AUDIO) else []
    if not path or not os.path.isdir(path):
        return []
    found = []
    for folder, inside, files in os.walk(os.path.abspath(path)):
        inside.sort()
        found += [os.path.join(folder, f) for f in sorted(files) if f.lower().endswith(AUDIO)]
    return found


def label(line):
    """How a queue line is listed: your own files by their file name."""
    what = split_song(line)[0]
    return os.path.splitext(os.path.basename(what))[0] if os.path.isfile(what) else show_song(line)


def needs_search(query):
    return "://" not in query and not os.path.exists(query)


def start_search(query, out, count=5):
    return subprocess.Popen(
        ["yt-dlp", "--quiet", "--no-warnings", "--flat-playlist", "-J", "--", f"ytsearch{count}:{query}"],
        stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL, start_new_session=True)


def best_hit(path, query, length):
    try:
        with open(path) as f:
            hits = [h for h in json.load(f)["entries"] if h and h.get("url")]
        return max(enumerate(hits), key=lambda x: score(x[1], query, length, x[0]))[1]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def video_info(url):
    """The song details and captions yt-dlp knows for a video."""
    try:
        out = subprocess.run(["yt-dlp", "--quiet", "--no-warnings", "--no-playlist", "-J", "--", url],
                             capture_output=True, text=True, timeout=30).stdout
        return json.loads(out)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def captions(info):
    """Timed lines from captions someone uploaded (never the automatic ones)."""
    subs = {k: v for k, v in (info.get("subtitles") or {}).items() if k != "live_chat"}
    # the song's own language; a translation would be worse than nothing
    lang = info.get("language")
    key = next((k for k in subs if lang and k.split("-")[0] == lang.split("-")[0]), None)
    if not key:
        key = next(iter(subs)) if len(subs) == 1 else next((k for k in subs if k.startswith("en")), None)
    url = next((f["url"] for f in subs.get(key, []) if f.get("ext") == "json3"), None)
    if not url:
        return []
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            events = json.load(r)["events"]
        lines = []
        for e in events:
            text = "".join(seg.get("utf8", "") for seg in e.get("segs", []))
            text = " ".join(text.replace("♪", " ").split())
            if text and not re.fullmatch(r"[\[(].*[\])]", text):  # skip "[Music]"
                lines.append((e["tStartMs"] / 1000, text))
        return lines
    except Exception:
        return []


PROVIDERS = ("auto", "lrclib", "netease", "captions")


def netease_api(path, **params):
    url = f"https://music.163.com/api/{path}?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0",
                                               "Referer": "https://music.163.com/"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


def netease(name, duration):
    """Timed lines from NetEase Cloud Music (unofficial, no key), or []."""
    found = netease_api("search/get", s=name, type=1, limit=10)
    wanted = words(name)
    hits = []
    for song in (found.get("result") or {}).get("songs") or []:
        # the title must be in what we asked for, or it is some other song
        if words(re.sub(r"\(.*?\)", "", song.get("name", ""))) <= wanted:
            hits.append(song)
    gap = lambda h: abs(h.get("duration", 0) / 1000 - duration) if duration else 0
    for song in sorted(hits, key=gap)[:3]:
        text = (netease_api("song/lyric", id=song["id"], lv=1).get("lrc") or {}).get("lyric", "")
        lines = [(t, l) for t, l in parse_lrc(text)
                 if not re.match(r"\s*(作词|作曲|编曲|制作人|混音)\s*[:：]", l)]
        if len(lines) > 3:
            return lines
    return []


def find_lyrics(artist, title, duration, query="", url="", info=None, provider="auto"):
    """Returns (lines, synced, note)."""
    if info is None:
        info = video_info(url) if url else {}
    query = name_of(query)
    tries = []
    who = ", ".join(info.get("artists") or []) or info.get("artist") or ""
    if info.get("track") and who:  # the real song details beat the video title
        tries.append({"track_name": clean(info["track"]), "artist_name": who.split(",")[0]})
    if " - " in query:
        name, track = query.split(" - ", 1)
        tries.append({"track_name": clean(track), "artist_name": name.split(",")[0]})
    if artist:
        tries.append({"track_name": clean(title), "artist_name": artist})
    tries.append({"q": clean(f"{artist} {title}".strip())})
    if query:
        tries.append({"q": query})
    plain, far, failed = None, None, False
    gap = lambda h: abs((h.get("duration") or 0) - duration) if duration else 0
    for params in tries if provider in ("auto", "lrclib") else []:
        try:
            hits = api(params)
        except Exception:
            failed = True
            continue
        synced = [h for h in hits if h.get("syncedLyrics")]
        if synced:
            best = min(synced, key=gap)
            if gap(best) <= 3:
                return parse_lrc(best["syncedLyrics"]), True, ""
            if not far or gap(best) < gap(far):
                far = best
        plain = plain or next((h["plainLyrics"] for h in hits if h.get("plainLyrics")), None)
    if provider in ("auto", "captions"):
        lines = captions(info)  # timed to this very video
        if len(lines) > 3:
            return lines, True, "using the video's captions"
    if provider == "netease":  # unofficial, so opt-in only
        track = info.get("track") or ""
        name = f"{who} {clean(track)}" if track and who else clean(f"{artist} {title}".strip())
        try:
            lines = netease(name, duration)
        except Exception:
            lines, failed = [], True
        if lines:
            return lines, True, "lyrics from NetEase"
    if far:
        note = "timing may drift, nudge with [ ]" if gap(far) > 5 else ""
        return parse_lrc(far["syncedLyrics"]), True, note
    if plain:
        return [(0, l) for l in plain.splitlines()], False, "unsynced, scrolling by estimate"
    if failed:
        return [], False, "couldn't reach the lyrics provider"
    return [], False, "no lyrics found" if provider == "auto" else f"no lyrics on {provider}"


class Preloader:
    """Downloads the next queued song ahead of time, to a temporary folder."""

    def __init__(self):
        self.query, self.proc, self.dir, self.step = None, None, None, None

    def want(self, query):
        """Call every frame: keeps the download in step with the next queued song."""
        if query != self.query:
            self.close()
            self.query = query
            if not query or os.path.exists(query) or not shutil.which("yt-dlp"):
                return
            self.dir = tempfile.mkdtemp(prefix="lahar-")
            what, _ = split_song(query)
            if needs_search(what):
                self.step = "search"
                with open(os.path.join(self.dir, "search.json"), "w") as out:
                    self.proc = start_search(what, out)
            else:
                self.download(what)
        elif self.step == "search" and self.proc.poll() is not None:
            what, length = split_song(query)
            hit = best_hit(os.path.join(self.dir, "search.json"), what, length)
            self.download(hit["url"] if hit else f"ytsearch1:{what}")

    def download(self, target):
        self.step = "download"
        with open(os.path.join(self.dir, "info.json"), "w") as out:
            self.proc = subprocess.Popen(
                ["yt-dlp", "--quiet", "--no-warnings", "--no-playlist", "-f", "bestaudio/best",
                 "-o", os.path.join(self.dir, "audio.%(ext)s"), "--no-simulate", "--print",
                 "after_move:%(.{filepath,title,duration,webpage_url,track,artist,artists,"
                 "language,subtitles})j", "--", target],
                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL,
                start_new_session=True)  # so ffmpeg children can be stopped too

    def ready(self):
        """Details of the finished download, or None."""
        if self.step != "download" or self.proc.poll() != 0:
            return None
        try:
            with open(os.path.join(self.dir, "info.json")) as f:
                info = json.loads(f.readline())
            if os.path.isfile(info["filepath"]):
                return dict(info, dir=self.dir)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def take(self, query):
        """Hand a finished download to the player, which then deletes it."""
        info = self.ready() if query == self.query else None
        if info:
            self.query, self.proc, self.dir, self.step = None, None, None, None
        return info

    def close(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except OSError:
                pass
            self.proc.wait()
        if self.dir:
            shutil.rmtree(self.dir, ignore_errors=True)
        self.query, self.proc, self.dir, self.step = None, None, None, None


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def save_json(path, data):
    """Write through a temporary file. Returns False if it couldn't."""
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(path + ".tmp", path)
        return True
    except OSError:
        return False


LYRICS_LOCK = threading.Lock()


def song_key(artist, title):
    return f"{artist}|{title}".lower()


def remember_lyrics(key, result):
    """Keep lyrics that were found; use the kept ones when none can be fetched."""
    path = os.path.join(HERE, "lyrics.json")
    with LYRICS_LOCK:
        kept = load_json(path, {})
        if result[0]:
            kept[key] = list(result)
            save_json(path, kept)
            return result
        return tuple(kept[key]) if key in kept else result


HELP = [("/", "search and play"), ("f", "search and choose"), ("o", "play your own files"),
        ("a", "add to the queue"),
        ("n", "next queued song"), ("r", "previous song"), ("space", "pause or resume"),
        ("← →", "seek 5 seconds"), ("9  0", "volume down or up"), ("d", "download song"),
        ("+", "add to a playlist"), ("u", "queue"), ("p", "playlists"), ("i", "taste profile"),
        ("[  ]", "lyric timing (remembered)"), ("t", "text style"), ("b", "bar style"),
        ("v", "centre view"), ("e", "next edit preset"), ("m", "simple or full view"), (",", "settings"),
        ("s", "stop"), ("q", "quit")]


# shown and accepted once per run, before the first download
AGREE = "type I ACCEPT"
NOTICE = ("Only save content that you own, that is",
          "openly licensed, or that you have permission",
          "to download. Some services, including",
          "YouTube, restrict downloading in their terms.",
          "",
          "By typing I ACCEPT you confirm that you have",
          "the right to save what you download, and that",
          "you are responsible for how you use it.")


def agreed_to(text):
    return " ".join(text.lower().split()).rstrip(".") == "i accept"


class Downloader:
    """Saves songs to ~/Music/lahar in the background."""

    def __init__(self, folder=None):
        self.folder = folder or os.path.join(os.path.expanduser("~"), "Music", "lahar")
        self.jobs = {}  # queue line -> its search or download
        self.index = load_json(os.path.join(self.folder, "saved.json"), {})

    def key(self, line):
        what, _ = split_song(line)
        return what if "://" in what else clean(name_of(line)).lower()

    def saved(self, line):
        """The saved file's details, or None."""
        entry = self.index.get(self.key(line))
        return entry if entry and os.path.isfile(entry.get("path", "")) else None

    def start(self, line, alias=""):
        """Begin saving a queue line. Returns the message to show."""
        what, _ = split_song(line)
        name = clean(name_of(line))
        if line in self.jobs:
            return f"already downloading: {name}"
        if self.saved(line):
            return f"already saved: {name}"
        if os.path.exists(what):
            return f"already on your computer: {what}"
        if not shutil.which("yt-dlp"):
            return "downloading needs yt-dlp"
        job = {"name": name, "alias": alias, "pct": ""}
        try:
            os.makedirs(self.folder, exist_ok=True)
            fd, job["log"] = tempfile.mkstemp(prefix="lahar-", suffix=".log")
            os.close(fd)
            if needs_search(what):  # pick the same upload that playing would
                job["found"] = tempfile.NamedTemporaryFile("r", suffix=".json", delete=False).name
                with open(job["found"], "w") as out:
                    job["proc"] = start_search(what, out)
            else:
                self.fetch(job, what)
        except OSError as e:
            self.forget(job)
            return f"couldn't download: {e}"
        self.jobs[line] = job
        return f"downloading: {name}"

    def fetch(self, job, target):
        extra = ["--extract-audio", "--embed-metadata"] if shutil.which("ffmpeg") else []
        with open(job["log"], "a") as out:
            job["proc"] = subprocess.Popen(
                ["yt-dlp", "--quiet", "--no-warnings", "--no-playlist", "-f", "bestaudio/best", *extra,
                 "-P", self.folder, "-o", "%(title)s [%(id)s].%(ext)s", "--no-simulate",
                 "--progress", "--newline", "--progress-template",
                 "download:PROGRESS %(progress._percent_str)s",
                 "--print", "after_move:SAVED %(.{filepath,title,webpage_url})j", "--", target],
                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                start_new_session=True)

    def read(self, job):
        try:
            with open(job["log"], errors="replace") as f:
                return f.read().splitlines()
        except OSError:
            return []

    def status(self):
        return "   ".join(f"↓ {j['name'][:30]} {j['pct']}".rstrip() for j in self.jobs.values())

    def tick(self):
        """A message when a download finishes or fails, otherwise None."""
        for line, job in list(self.jobs.items()):
            if job["proc"].poll() is None:
                if not job.get("found"):
                    done = [l for l in self.read(job)[-5:] if l.startswith("PROGRESS ")]
                    job["pct"] = done[-1][9:].strip() if done else job["pct"]
                continue
            if job.get("found"):
                what, length = split_song(line)
                hit = best_hit(job["found"], what, length)
                os.unlink(job.pop("found"))
                try:
                    self.fetch(job, hit["url"] if hit else f"ytsearch1:{what}")
                    continue
                except OSError:
                    pass
            del self.jobs[line]
            info = None
            for text in self.read(job):
                if text.startswith("SAVED "):
                    try:
                        info = json.loads(text[6:])
                    except ValueError:
                        pass
            self.forget(job)
            if job["proc"].returncode != 0 or not info or not info.get("filepath"):
                return f"download failed: {job['name']}"
            entry = {"path": info["filepath"], "title": info.get("title") or job["name"],
                     "url": info.get("webpage_url") or ""}
            for name in filter(None, (line, job["alias"], entry["url"] and f"x <{entry['url']}>")):
                self.index[self.key(name)] = entry
            save_json(os.path.join(self.folder, "saved.json"), self.index)
            return f"saved: {entry['title']}"

    def forget(self, job):
        for name in ("log", "found"):
            if job.get(name) and os.path.exists(job[name]):
                os.unlink(job[name])

    def close(self):
        for job in self.jobs.values():
            if job["proc"].poll() is None:
                try:
                    os.killpg(job["proc"].pid, signal.SIGKILL)
                except OSError:
                    pass
                job["proc"].wait()
            self.forget(job)
        self.jobs = {}


class Mpv:
    def __init__(self):
        self.proc, self.query, self.info = None, "", None
        self.serial = 0  # counts songs, so a replay is a new play
        self.found, self.url, self.title = None, "", ""  # pending search results, video address
        self.sock = os.path.join(tempfile.gettempdir(), f"lahar-{os.getpid()}.sock")
        self.volume = load_json(os.path.join(HERE, "volume.json"), {}).get("volume")

    def change_volume(self, step):
        """Louder or quieter; remembered for later songs. Returns the new level."""
        now = self.cmd("get_property", "volume")
        now = now if now is not None else self.volume if self.volume is not None else 100
        self.volume = max(0, min(130, round(now + step)))
        self.cmd("set_property", "volume", self.volume)
        save_json(os.path.join(HERE, "volume.json"), {"volume": self.volume})
        return self.volume

    def play(self, query, info=None, saved=None):
        """info is a finished preload of this query, saved a downloaded copy of it."""
        self.stop()
        self.query, self.info = query, info
        self.serial += 1
        what, _ = split_song(query)
        name = name_of(query)
        if saved:
            self.start(saved["path"], saved.get("title") or name, saved.get("url"))
        elif info:
            self.start(info["filepath"], info.get("title") or name, info.get("webpage_url"))
        elif needs_search(what):
            self.found = tempfile.NamedTemporaryFile("r", suffix=".json", delete=False).name
            with open(self.found, "w") as out:
                self.proc = start_search(what, out)
        else:
            self.start(what, name if name != what else "", url=what if "://" in what else "")

    def start(self, target, title="", url=""):
        self.url, self.title = url or "", title
        extra = [f"--force-media-title={title}"] if title else []
        if self.volume is not None:
            extra.append(f"--volume={self.volume}")
        self.proc = subprocess.Popen(
            ["mpv", "--no-video", "--ytdl-format=bestaudio/best", "--no-terminal", f"--input-ipc-server={self.sock}", *extra, target],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def tick(self):
        """Once the search is done, play the best result."""
        if self.found and self.proc.poll() is not None:
            what, length = split_song(self.query)
            hit = best_hit(self.found, what, length)
            os.unlink(self.found)
            self.found = None
            if hit:
                self.start(hit["url"], hit.get("title") or what, hit["url"])
            else:
                self.start(f"ytdl://ytsearch1:{what}")

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def cmd(self, *args):
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(0.2)
                s.connect(self.sock)
                s.sendall((json.dumps({"command": args, "request_id": 1}) + "\n").encode())
                with s.makefile() as f:
                    for line in f:
                        msg = json.loads(line)
                        if msg.get("request_id") == 1:
                            return msg.get("data")
        except (OSError, ValueError):
            return None

    def state(self):
        pos = self.cmd("get_property", "time-pos")
        if pos is None:
            return {"loading": True, "title": name_of(self.query)}
        meta = self.cmd("get_property", "metadata") or {}
        meta = {k.lower(): v for k, v in meta.items()}
        found = {
            # the title we set is steady; mpv can be slow to answer at first
            "title": self.title or self.cmd("get_property", "media-title") or name_of(self.query),
            "artist": "",  # YouTube 'artist' is often the uploader
            "uploader": meta.get("uploader", ""),
            "pos": pos,
            "dur": self.cmd("get_property", "duration") or 0,
            "paused": bool(self.cmd("get_property", "pause")),
            "query": self.query, "source": "mpv", "url": self.url,
            "art": youtube_thumb((self.info or {}).get("webpage_url"), meta.get("purl"),
                                 self.cmd("get_property", "path"), self.url),
        }
        path = self.cmd("get_property", "path") or ""
        found["file"] = path if os.path.isfile(path) else ""
        what = split_song(self.query)[0]
        if os.path.isfile(what):  # your own file: use its tags or name, never its path
            stem = os.path.splitext(os.path.basename(what))[0]
            artist, title = meta.get("artist", ""), meta.get("title") or stem
            found.update(title=title, artist=artist,
                         query=f"{artist} - {title}" if artist else stem)
        return found

    def stop(self):
        if self.alive():
            self.proc.terminate()
            self.proc.wait()
        self.proc, self.url, self.title = None, "", ""
        if self.found:
            os.unlink(self.found)
            self.found = None
        if self.info:
            shutil.rmtree(self.info["dir"], ignore_errors=True)
            self.info = None
        if os.path.exists(self.sock):
            os.unlink(self.sock)


class Mpris:
    FMT = "\x1f".join("{{%s}}" % k for k in
                      ("playerName", "status", "artist", "title", "position", "mpris:length",
                       "mpris:artUrl", "xesam:url"))

    def __init__(self):
        self.cache, self.stamp = None, 0

    def state(self):
        now = time.monotonic()
        if now - self.stamp > 0.5:
            self.stamp, self.cache = now, self.poll()
        if not self.cache:
            return None
        s = dict(self.cache)
        if not s["paused"]:
            s["pos"] += now - self.stamp
        return s

    def poll(self):
        try:
            out = subprocess.run(["playerctl", "--all-players", "metadata", "--format", self.FMT],
                                 capture_output=True, text=True, timeout=1).stdout
        except (OSError, subprocess.TimeoutExpired):
            return None
        rows = [r.split("\x1f") for r in out.splitlines()]
        rows = [r for r in rows if len(r) == 8 and r[3]]
        rows.sort(key=lambda r: r[1] != "Playing")
        if not rows:
            return None
        name, status, artist, title, pos, length, art, url = rows[0]
        return {"source": name, "artist": artist, "title": title, "query": "",
                "paused": status != "Playing", "art": art or youtube_thumb(url),
                "pos": float(pos or 0) / 1e6, "dur": float(length or 0) / 1e6}


def cw(ch):
    if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def width(s):
    return sum(map(cw, s))


def wrap(text, cols):
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if width(trial) <= cols:
            cur = trial
            continue
        if cur:
            lines.append(cur)
        cur = word
        while width(cur) > cols:
            cut = len(cur)
            while width(cur[:cut]) > cols:
                cut -= 1
            lines.append(cur[:cut])
            cur = cur[cut:]
    return lines + [cur] if cur else lines or ["♪"]


def centre(text, cols, style=""):
    return " " * max(0, (cols - width(text)) // 2) + style + text + RESET


def fmt(t):
    return f"{int(t) // 60}:{int(t) % 60:02d}"


DOTS = ((1, 8), (2, 16), (4, 32), (64, 128))
THEME = [(203, 166, 247), (137, 180, 250), (148, 226, 213)]  # fallback


def query_theme(fd):
    """Ask the terminal for its magenta/blue/cyan, so we match the rice."""
    sys.stdout.write("".join(f"\x1b]4;{n};?\x07" for n in (5, 4, 6)))
    sys.stdout.flush()
    buf, end = "", time.monotonic() + 0.3
    while time.monotonic() < end and buf.count("rgb:") < 3:
        if select.select([fd], [], [], 0.05)[0]:
            buf += os.read(fd, 1024).decode(errors="ignore")
    found = re.findall(r"rgb:(\w+)/(\w+)/(\w+)", buf)
    if len(found) == 3:
        THEME[:] = [tuple(int(v[:2], 16) for v in c) for c in found]


def palette_from(img):
    """Three readable accent colours from a cover, or None."""
    small = img.convert("RGB").resize((64, 64)).quantize(12).convert("RGB")
    found = []
    for n, rgb in small.getcolors(4096):
        h, sat, val = colorsys.rgb_to_hsv(*(v / 255 for v in rgb))
        if val > 0.18:  # skip black bars and shadows
            found.append((n ** 0.5 * (0.08 + sat) * val, h, sat, val))
    if not found:
        return None
    found.sort(reverse=True)
    picks = []
    for _, h, sat, val in found:
        apart = all(min(abs(h - p[0]), 1 - abs(h - p[0])) > 0.04 for p in picks)
        if not picks or (apart and sat > 0.2):
            picks.append((h, sat))
        if len(picks) == 3:
            break
    out = []
    for i in range(3):
        h, sat = picks[i % len(picks)]
        # one-colour covers still get a gradient, by stepping the saturation
        sat = 0 if sat < 0.12 else max(0.3, min(0.7, sat)) - 0.12 * (i // len(picks))
        out.append(tuple(int(v * 255) for v in colorsys.hsv_to_rgb(h, max(0, sat), 0.97)))
    return out


class Covers:
    def __init__(self):
        self.base, self.cache = list(THEME), {}
        self.images, self.made = {}, (None, None)  # covers, last backdrop

    def load(self, url):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "lahar/1.0"})
            with urllib.request.urlopen(req, timeout=10) as r:  # also handles file://
                img = Image.open(io.BytesIO(r.read())).convert("RGB")
            if "ytimg.com" in url and img.width * 3 == img.height * 4:
                bar = img.height // 8  # YouTube pads wide thumbnails with black
                img = img.crop((0, bar, img.width, img.height - bar))
            self.images[url] = img
            self.cache[url] = palette_from(img)
        except Exception:
            pass  # keep the theme colours

    def fetch(self, url):
        """Start loading a cover's colours, once."""
        if url and Image and url not in self.cache:
            self.cache[url] = None
            threading.Thread(target=self.load, args=(url,), daemon=True).start()

    def picture(self, name, size, dim):
        """One of your pictures, cropped to fit and darkened, as RGB bytes, or None."""
        key = (name, size, dim)
        if self.made[0] != key:
            try:
                from PIL import ImageEnhance, ImageOps, ImageStat
                with Image.open(os.path.join(HERE, "backgrounds", name)) as f:
                    img = ImageOps.fit(f.convert("RGB"), size, Image.LANCZOS)
                light = max(1, ImageStat.Stat(img.convert("L")).mean[0])
                level = min(dim / 100, dim * 1.4 / light)
                self.made = key, ImageEnhance.Brightness(img).enhance(level).tobytes()
            except Exception:
                self.made = key, None  # unreadable file: no background
        return self.made[1]

    def backdrop(self, url, size, dim):
        """The cover, blurred and darkened, as RGB bytes. Plain colour without one."""
        img = self.images.get(url)
        flat = None if img else mix(0, 0.14)
        key = (url if img else flat, size, dim)
        if self.made[0] != key:
            w, h = size
            if img:
                from PIL import ImageEnhance, ImageFilter, ImageOps, ImageStat
                small = ImageOps.fit(img, (64, max(2, 64 * h // w)))
                small = ImageEnhance.Color(small.filter(ImageFilter.GaussianBlur(7))).enhance(1.4)
                # pale covers are darkened further, so the lyrics stay readable
                light = max(1, ImageStat.Stat(small.convert("L")).mean[0])
                level = min(dim / 100, dim * 1.4 / light)
                small = ImageEnhance.Brightness(small).enhance(level)
                data = small.resize(size, Image.BICUBIC).tobytes()
            else:
                data = bytes(flat) * (w * h)
            self.made = key, data
        return self.made[1]

    def update(self, url, fixed=None):
        """Fade THEME towards a fixed theme, or else the cover's colours."""
        if fixed:
            url = ""
        self.fetch(url)
        target = fixed or self.cache.get(url) or self.base
        THEME[:] = [tuple(a + (b - a) * 0.08 for a, b in zip(c, d))
                    for c, d in zip(THEME, target)]


def youtube_thumb(*urls):
    for u in urls:
        m = re.search(r"(?:v=|youtu\.be/|/shorts/)([\w-]{11})", u or "")
        if m:
            return f"https://i.ytimg.com/vi/{m[1]}/hqdefault.jpg"
    return ""


def mix(x, k=1.0):
    x = max(0, min(1, x)) * (len(THEME) - 1)
    i = min(int(x), len(THEME) - 2)
    return tuple(int((p + (q - p) * (x - i)) * k) for p, q in zip(THEME[i], THEME[i + 1]))


class Video:
    """Decodes a song's video with ffmpeg, following the music's position."""
    FPS = 12
    TRIES, STALL, WAIT = 3, 20, 5  # attempts, seconds without a picture, pause between lookups

    def __init__(self):
        self.proc, self.spec, self.urls = None, None, {}
        self.frame, self.at, self.start, self.pos = None, None, 0, 0
        self.fails, self.failed, self.opened, self.problem = {}, {}, 0, ""

    def fail(self, target):
        self.fails[target] = self.fails.get(target, 0) + 1
        if self.fails[target] == self.TRIES:
            self.problem = "video unavailable, switch it off and on to try again"

    def resolve(self, target):
        """Find the small video stream behind a page address or search (slow)."""
        try:
            out = subprocess.run(
                ["yt-dlp", "--quiet", "--no-warnings", "--no-playlist", "-J",
                 "-f", "bv*[height<=360]/b[height<=360]/bv*/b", "--", target],
                capture_output=True, text=True, timeout=40).stdout
            info = json.loads(out)
            info = info["entries"][0] if "entries" in info else info
            self.urls[target] = info["url"], info.get("http_headers") or {}
        except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.TimeoutExpired):
            self.failed[target] = time.monotonic()
            self.urls[target] = False
            self.fail(target)

    def get(self, target, pos, size, dim):
        """The frame to show now as (bytes, width, height), or None."""
        if not target or not shutil.which("ffmpeg") or not shutil.which("yt-dlp"):
            self.close()
            if not target:  # switched off: start afresh next time
                self.urls = {k: v for k, v in self.urls.items() if v is not False}
                self.fails.clear()
            return None
        retry = (self.urls.get(target) is False and self.fails.get(target, 0) < self.TRIES
                 and time.monotonic() - self.failed[target] > self.WAIT)
        if target not in self.urls or retry:
            self.urls[target] = None
            threading.Thread(target=self.resolve, args=(target,), daemon=True).start()
        if not self.urls[target]:
            self.close()
            return None
        self.pos = pos
        now = self.start if self.at is None else self.at
        jumped = pos < now - 1.5 or (self.at is not None and pos > now + 8
                                     and self.proc.poll() is None)
        if (target, size, dim) != self.spec or jumped:
            self.open(target, pos, size, dim)
        elif self.broken():
            self.fail(target)
            tries = self.fails[target]
            if tries < self.TRIES:
                if tries > 1:  # the link itself may be bad or old: look it up again
                    del self.urls[target]
                    self.close()
                else:
                    self.open(target, pos, size, dim)
            elif self.proc.poll() is None:
                self.proc.kill()
        if self.at is not None:
            self.fails.pop(target, None)
        return (self.frame, *size) if self.frame else None

    def broken(self):
        """ffmpeg gave no picture, or died part way."""
        if self.fails.get(self.spec[0], 0) >= self.TRIES:
            return False
        code = self.proc.poll()
        if self.at is None:
            return code is not None or time.monotonic() - self.opened > self.STALL
        return code not in (None, 0)

    def open(self, target, pos, size, dim):
        keep = self.frame if self.spec == (target, size, dim) else None
        self.close()
        url, headers = self.urls[target]
        self.spec, self.frame, self.start = (target, size, dim), keep, max(0, pos)
        w, h = size
        k = dim / 100
        head = "".join(f"{a}: {b}\r\n" for a, b in headers.items())
        cmd = ["ffmpeg", "-loglevel", "quiet", "-nostdin"]
        if head and url.startswith("http"):
            cmd += ["-headers", head]
        cmd += ["-ss", f"{self.start:.2f}", "-i", url, "-an", "-vf",
                f"fps={self.FPS},scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                f"format=rgb24,lutrgb=r=val*{k}:g=val*{k}:b=val*{k}",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.opened = time.monotonic()
        threading.Thread(target=self.read, args=(self.proc, w * h * 3, self.start),
                         daemon=True).start()

    def read(self, proc, size, start):
        n = 0
        while proc is self.proc:
            data = proc.stdout.read(size)
            if len(data) < size:
                break
            due = start + n / self.FPS
            while proc is self.proc and due > self.pos + 0.05:  # wait for the music
                time.sleep(0.02)
            if proc is self.proc:
                self.frame, self.at = data, due
            n += 1
        proc.stdout.close()

    def close(self):
        proc, self.proc = self.proc, None
        if proc:
            proc.kill()
            proc.wait()
        self.spec, self.frame, self.at = None, None, None


def video_target(st, mode):
    """What to show behind this song, or "" for nothing."""
    if not st or st.get("loading") or mode == "off":
        return ""
    if mode == "music video":
        who = st.get("artist") or ""
        name = name_of(st.get("query") or "") or f"{who} {clean(st['title'])}".strip()
        return name if "://" in name else f"ytsearch1:{name} official music video"
    url = st.get("url") or ""
    return url if "://" in url else ""


class Picture:
    """Shows frames under the text using kitty's graphics protocol."""

    def __init__(self, base=7340, z=-1073741826, depth=24):
        self.last, self.id = None, 0
        self.base, self.z, self.depth = base, z, depth  # depth 32 has transparency

    def draw(self, frame, cols, rows, at=None):
        """Returns the escape codes needed, if any. at: the top left cell."""
        if frame is None:
            return self.clear()
        data, w, h = frame
        if (data, cols, rows, at) == self.last:
            return ""
        old, self.id, self.last = self.id, self.id % 2 + 1, (data, cols, rows, at)
        payload = base64.standard_b64encode(zlib.compress(data, 1)).decode()
        parts = [payload[i:i + 4096] for i in range(0, len(payload), 4096)]
        out = ["\x1b[%d;%dH" % (at[1] + 1, at[0] + 1)] if at else []
        for i, part in enumerate(parts):
            keys = (f"a=T,f={self.depth},o=z,s={w},v={h},i={self.base + self.id},c={cols},r={rows},"
                    f"z={self.z},C=1,q=2,") if not i else ""
            out.append(f"\x1b_G{keys}m={int(i < len(parts) - 1)};{part}\x1b\\")
        if old:
            out.append(f"\x1b_Ga=d,d=I,i={self.base + old},q=2\x1b\\")
        return "".join(out)

    def clear(self):
        if not self.last:
            return ""
        self.last = None
        return "".join(f"\x1b_Ga=d,d=I,i={self.base + n},q=2\x1b\\" for n in (1, 2))


class Generative:
    """Art painted by the music: every hit blooms a soft shape that drifts and fades.

    Low notes land on the left and high notes on the right. Each song is seeded
    by its name, so it lays out in its own way. Colours follow the theme.
    """

    def __init__(self):
        self.song, self.rng = None, random.Random()
        self.blooms, self.prev = [], [0.0] * 32
        self.last, self.hit, self.usual = time.monotonic(), 0.0, 0.0

    def listen(self, song, bands, playing):
        now = time.monotonic()
        dt, self.last = min(0.1, now - self.last), now
        if song != self.song:
            self.song, self.blooms, self.hit = song, [], 0.0
            self.rng = random.Random(song)
        rise = [max(0, v - p) if playing else 0 for v, p in zip(bands, self.prev)]
        self.prev = list(bands)
        flux = sum(rise) / len(rise)
        hit = flux > self.usual * 1.6 + 0.015 and now - self.hit > 0.18
        self.usual += (flux - self.usual) * min(1, dt * 1.5)
        for bloom in self.blooms:
            bloom["age"] += dt if playing else dt / 4
        self.blooms = [b for b in self.blooms if b["age"] < b["life"]]
        if hit or now - self.hit > 1.8:  # quiet passages still get the odd one
            band = rise.index(max(rise)) if hit else self.rng.randrange(len(bands))
            self.hit, tone = now, band / (len(bands) - 1)
            self.blooms = self.blooms[-13:] + [{
                "x": 0.08 + 0.84 * tone + self.rng.uniform(-0.1, 0.1),
                "y": self.rng.uniform(0.05, 0.95),
                "dx": self.rng.uniform(-0.02, 0.02), "dy": self.rng.uniform(-0.035, 0.01),
                "size": 0.16 + min(0.24, flux * 2) + 0.08 * (1 - tone),
                "tone": tone, "age": 0.0, "life": self.rng.uniform(3.5, 6.0)}]

    def frame(self, size, dim):
        """RGB bytes of the blooms over a near-black tint of the theme."""
        w, h = size
        base = mix(0.5, 0.11)
        px = [list(map(float, base)) for _ in range(w * h)]
        for b in self.blooms:
            part = b["age"] / b["life"]
            fade = min(1, b["age"] * 5) * (1 - part) ** 1.5 * 0.75
            colour = mix(b["tone"], 0.55)  # kept deep, so the lyrics stand out
            cx, cy = (b["x"] + b["dx"] * b["age"]) * w, (b["y"] + b["dy"] * b["age"]) * h
            r = b["size"] * (0.7 + 0.9 * part) * h
            for y in range(max(0, int(cy - r)), min(h, int(cy + r) + 1)):
                for x in range(max(0, int(cx - r)), min(w, int(cx + r) + 1)):
                    k = 1 - ((x - cx) ** 2 + (y - cy) ** 2) / (r * r)
                    if k > 0:
                        k *= k * fade
                        p = px[y * w + x]
                        p[0] += (colour[0] - p[0]) * k
                        p[1] += (colour[1] - p[1]) * k
                        p[2] += (colour[2] - p[2]) * k
        level = dim / 40
        return bytes(min(255, int(v * level)) for p in px for v in p)


class Canvas:
    def __init__(self, cols, rows):
        self.cols, self.rows = cols, rows
        self.cells = [[(" ", None, False)] * cols for _ in range(rows)]
        self.dots = {}
        self.pixels, self.solid = None, set()  # video behind, cells covering it
        self.art = {}  # cell -> (top, bottom) colours, None where see-through

    def dot(self, x, y, colour):
        cx, cy = x // 2, y // 4
        if 0 <= cx < self.cols and 0 <= cy < self.rows:
            bits, _ = self.dots.get((cx, cy), (0, None))
            self.dots[cx, cy] = (bits | DOTS[y % 4][x % 2], colour)

    def text(self, y, s, colour, bold=False):
        x = max(0, (self.cols - width(s)) // 2)
        if not 0 <= y < self.rows:
            return
        for ch in s:
            n = cw(ch)
            if n == 0 and x:
                c, col, bo = self.cells[y][x - 1]
                self.cells[y][x - 1] = (c + ch, col, bo)
                continue
            if x + n > self.cols:
                break
            self.cells[y][x] = (ch, colour, bold)
            if n == 2:
                self.cells[y][x + 1] = ("", colour, bold)
            x += n

    def output(self):
        for (x, y), (bits, colour) in self.dots.items():
            if self.cells[y][x][0] == " ":
                self.cells[y][x] = (chr(0x2800 + bits), colour, False)
        lines = []
        px = self.pixels
        for y, row in enumerate(self.cells):
            out, last = [], None
            for x, (ch, colour, bold) in enumerate(row):
                back = (24, 24, 34) if (x, y) in self.solid else None
                if (x, y) in self.art and not back and ch == " ":
                    top, low = self.art[x, y]
                    if px:
                        i = (y * 2 * self.cols + x) * 3
                        top = top or tuple(px[i:i + 3])
                        low = low or tuple(px[i + self.cols * 3:i + self.cols * 3 + 3])
                    if top:
                        ch, colour, back = "▀", top, low
                    elif low:
                        ch, colour = "▄", low
                elif px and not back:
                    i = (y * 2 * self.cols + x) * 3
                    top, low = px[i:i + 3], px[i + self.cols * 3:i + self.cols * 3 + 3]
                    if ch == " ":  # two pixels per empty cell
                        ch, colour, back = "▀", tuple(top), tuple(low)
                    else:
                        back = tuple((a + b) // 2 for a, b in zip(top, low))
                if (colour, bold, back) != last:
                    last = (colour, bold, back)
                    out.append(RESET + (BOLD if bold else ""))
                    if colour:
                        out.append("\x1b[38;2;%d;%d;%dm" % colour)
                    if back:
                        out.append("\x1b[48;2;%d;%d;%dm" % back)
                out.append(ch)
            lines.append("".join(out) + RESET + "\x1b[K")
        return "\n".join(lines)


def _pick_script_char(text):
    """Pick the first non-ASCII letter (skipping punctuation like curly quotes)."""
    for ch in text:
        if ord(ch) > 127 and unicodedata.category(ch).startswith("L"):
            return ch
    return next((c for c in text if ord(c) > 127), "a")


def _is_rtl(text):
    """True if text contains Hebrew, Arabic, Syriac, or Thaana letters."""
    return any("֐" <= ch <= "ࣿ" for ch in text)


def _grapheme_chunks(word):
    """Split a spaceless word into base-char + combining-mark clusters."""
    chunks = []
    for ch in word:
        if chunks and unicodedata.category(ch) in ("Mn", "Me", "Cf"):
            chunks[-1] += ch
        else:
            chunks.append(ch)
    return chunks


@functools.lru_cache(maxsize=64)
def font_file(char):
    """Find a font covering char without forcing italic on scripts that lack it."""
    code = f"{ord(char):x}"
    queries = (
        f"sans:bold:italic:charset={code}" if ord(char) < 0x180 else f"sans:bold:charset={code}",
        f"sans:charset={code}",
    )
    for query in queries:
        try:
            out = subprocess.run(
                ["fc-match", "-f", "%{file}", query],
                capture_output=True, text=True, timeout=1).stdout.strip()
            if out:
                return out
        except (OSError, subprocess.TimeoutExpired):
            return None
    return None


def _wrap_for_font(text, font, max_w):
    """Wrap on spaces when possible, falling back to cluster breaks for CJK/Thai."""
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if not cur and font.getlength(word) > max_w:
            part = ""
            for g in _grapheme_chunks(word):
                if part and font.getlength(part + g) > max_w:
                    lines.append(part)
                    part = g
                else:
                    part += g
            cur = part
        elif cur and font.getlength(trial) > max_w:
            lines.append(cur)
            if font.getlength(word) > max_w:
                part = ""
                for g in _grapheme_chunks(word):
                    if part and font.getlength(part + g) > max_w:
                        lines.append(part)
                        part = g
                    else:
                        part += g
                cur = part
            else:
                cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines or [text]


@functools.lru_cache(maxsize=64)
def big_text(text, max_w, max_h, face=None, sizes=(30, 15, -2)):
    """Lay out text as lit dots. Returns (dots, width, height) or None."""
    if not ImageFont:
        return None
    path = face or font_file(_pick_script_char(text))
    if not path:
        return None
    rtl = _is_rtl(text)
    for size in range(*sizes):
        font = ImageFont.truetype(path, size)
        lines = _wrap_for_font(text, font, max_w)
        step = int(size * 1.25)
        h = step * len(lines)
        if h <= max_h and all(font.getlength(l) <= max_w for l in lines):
            img = Image.new("L", (max_w, h))
            draw = ImageDraw.Draw(img)
            for n, line in enumerate(lines):
                draw.text((max_w / 2, n * step + step / 2), line, 255, font=font, anchor="mm")
            px = img.load()
            # line by line; sweep right-to-left for RTL scripts
            dots = [
                (x, y, (y // step + ((max_w - 1 - x) if rtl else x) / max_w) / len(lines))
                for y in range(h) for x in range(max_w) if px[x, y] > 110
            ]
            return dots, max_w, h
    return None


class Spectrum:
    """Real bands from cava if installed, otherwise a gentle idle wave."""
    N = 32

    def __init__(self):
        self.raw, self.smooth, self.proc = None, [0.0] * self.N, None
        if not shutil.which("cava"):
            return
        with tempfile.NamedTemporaryFile("w", suffix=".cava", delete=False) as f:
            f.write(f"[general]\nbars={self.N}\nframerate=30\n[output]\nmethod=raw\n"
                    "raw_target=/dev/stdout\ndata_format=ascii\nascii_max_range=100\n"
                    "channels=mono\n")
        self.config = f.name
        self.proc = subprocess.Popen(["cava", "-p", f.name], stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True)
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.proc.stdout:
            vals = [int(v) / 100 for v in line.split(";") if v.strip()]
            if len(vals) == self.N:
                self.raw = vals

    def bands(self, playing):
        t = time.monotonic()
        target = self.raw
        if target is None or self.proc.poll() is not None:
            target = [(0.25 + 0.2 * math.sin(t * 2.3 + i * 0.45) * math.sin(t * 1.1 - i * 0.2))
                      if playing else 0.04 for i in range(self.N)]
        self.smooth = [s + (v - s) * 0.35 for s, v in zip(self.smooth, target)]
        return self.smooth

    def close(self):
        if self.proc:
            self.proc.terminate()
            os.unlink(self.config)


# ---- hype moments ---------------------------------------------------------
STEP = 0.25  # seconds of audio behind each loudness reading


def find_hype(levels, most=4):
    """Loudness readings -> [(start, end)] in seconds of the most intense parts."""
    n, span = len(levels), int(4 / STEP)
    if n < span * 4:
        return []
    typical = sorted(levels)[n // 2]
    mean = lambda a, b: sum(levels[a:b]) / max(1, b - a)
    ranked = []
    for i in range(span, n - span):
        ahead = mean(i, i + span)
        if ahead > typical * 1.15:  # loud, and better still if it just jumped
            ranked.append((ahead + 2 * max(0, ahead - mean(i - span, i)), i))
    found = []
    for _, i in sorted(ranked, reverse=True):
        start, end = i * STEP, i + span
        while end < min(n - 1, i + span * 3) and mean(end, end + 4) > typical * 1.15:
            end += 1
        if all(end * STEP + 8 < a or start > b + 8 for a, b in found):
            found.append((start, end * STEP))
        if len(found) == most:
            break
    return sorted(found)


class Hype:
    """How intense the song is right now, from 0 to 1.

    A file on disk is read through first, so the moments are known in advance.
    Anything else is judged as it plays, which needs cava."""
    RATE = 8000

    def __init__(self):
        self.files, self.level, self.stamp = {}, 0.0, time.monotonic()
        self.song, self.fast, self.slow, self.since, self.until, self.ready = None, 0, None, 0, 0, 0

    def analyse(self, path):
        levels, size = [], int(self.RATE * STEP) * 2
        try:
            proc = subprocess.Popen(
                ["ffmpeg", "-loglevel", "quiet", "-nostdin", "-i", path, "-vn", "-ac", "1",
                 "-ar", str(self.RATE), "-f", "s16le", "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            with proc:
                while len(data := proc.stdout.read(size)) == size:
                    samples = array.array("h", data)
                    levels.append(math.sqrt(sum(v * v for v in samples) / len(samples)))
            self.files[path] = find_hype(levels) if proc.returncode == 0 else None
        except (OSError, ValueError):
            self.files[path] = None

    def live(self, raw, now):
        """Is the music much louder than it has been lately?"""
        loud = sum(raw) / len(raw)
        if self.slow is None:  # start from how the song sounds now, not from silence
            self.fast = self.slow = loud
        step = min(0.2, now - self.stamp)
        self.fast += (loud - self.fast) * min(1, step / 0.4)
        self.slow += (loud - self.slow) * min(1, step / 8)
        if self.until:
            if now - self.since > 12 or self.fast < self.slow * 1.05:
                self.until, self.ready = 0, now + 15
        elif now > self.ready and self.fast > 0.12 and self.fast > self.slow * 1.25:
            self.until, self.since = 1, now
        return bool(self.until)

    def update(self, st, raw):
        now, on = time.monotonic(), False
        if st and not st.get("loading") and not st.get("paused", True):
            song = (st.get("artist"), st.get("title"))
            if song != self.song:  # a new song starts calm
                self.song, self.until, self.slow = song, 0, None
                self.ready = now + 8
            path = st.get("file")
            if path and shutil.which("ffmpeg"):
                if path not in self.files:
                    self.files[path] = None
                    threading.Thread(target=self.analyse, args=(path,), daemon=True).start()
            if path and self.files.get(path) is not None:
                on = any(a <= st["pos"] < b for a, b in self.files[path])
            elif raw:
                on = self.live(raw, now)
        step = min(0.2, now - self.stamp)
        self.stamp = now
        self.level = max(0.0, min(1.0, self.level + (step * 3 if on else -step)))
        return self.level


def hype_effects(c, bands, level):
    """Fireworks, streaks from the middle and a glowing frame. No full-screen flashing."""
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    bass = min(1, sum(bands[:8]) / 8 * 1.5)
    for i in range(int(70 * level)):  # streaks
        angle, age = i * 2.39996, (t * (0.7 + i % 5 * 0.12) + i * 0.137) % 1
        for tail in range(4):
            r = max(0, age - tail * 0.018)
            c.dot(int(w / 2 + math.cos(angle) * r * w * 0.6),
                  int(h / 2 + math.sin(angle) * r * h * 0.7), mix(i % 9 / 8, 0.4 + r * 0.6))
    for b in range(5):  # bursts
        clock = t / 1.3 + b / 5
        turn, age = int(clock), clock % 1
        x = w * (0.12 + (turn * 0.618 + b * 0.21) % 0.76)
        y = h * (0.12 + (turn * 0.367 + b * 0.43) % 0.55)
        for k in range(int(36 * level)):
            angle = k * math.tau / 36
            r = age * min(w, h) * (0.3 if k % 2 else 0.2)
            c.dot(int(x + r * math.cos(angle)), int(y + r * math.sin(angle) + age * age * 8),
                  mix((b + k % 3) / 6, 1 - age * 0.7))
    depth = int(level * (2 + bass * 6))  # frame
    for d in range(depth):
        colour = mix(d / 8, 1 - d / 10)
        for x in range(d % 2, w, 2):
            c.dot(x, d, colour)
            c.dot(x, h - 1 - d, colour)
        for y in range(d % 2, h, 2):
            c.dot(d, y, colour)
            c.dot(w - 1 - d, y, colour)


# ---- styles -------------------------------------------------------------
# Put your own in styles.py beside this script.
# A text style draws the current line and returns how many rows it used
# above and below line.mid. A bar style draws the spectrum around row `mid`.
TEXT_STYLES, BAR_STYLES = {}, {}
HERE = os.path.dirname(os.path.realpath(__file__))  # works through symlinks
INKS = {"grey": (105, 108, 130), "white": (205, 208, 225), "unlit": (125, 128, 150)}
GREY, WHITE, UNLIT = INKS.values()

# "cover" follows the album art, "terminal" your terminal's colours.
# The rest are fixed: three accents, then the greys that go with them.
THEMES = {"cover": None, "terminal": None}


def theme(name, accents, grey=INKS["grey"], white=INKS["white"], unlit=INKS["unlit"]):
    THEMES.setdefault(name, (accents, grey, white, unlit))


theme("lahar", [(242, 106, 27), (255, 241, 208), (15, 157, 148)],
      (128, 112, 100), (255, 241, 208), (140, 124, 110))
theme("mocha", [(203, 166, 247), (137, 180, 250), (148, 226, 213)],
      (108, 112, 134), (205, 214, 244), (127, 132, 156))
theme("gruvbox", [(251, 73, 52), (250, 189, 47), (184, 187, 38)],
      (146, 131, 116), (235, 219, 178), (124, 111, 100))
theme("nord", [(180, 142, 173), (129, 161, 193), (143, 188, 187)],
      (97, 110, 136), (216, 222, 233), (118, 130, 154))
theme("tokyo", [(247, 118, 142), (187, 154, 247), (125, 207, 255)],
      (86, 95, 137), (192, 202, 245), (110, 118, 160))
theme("mono", [(150, 150, 150), (240, 240, 240), (180, 180, 180)],
      (110, 110, 110), (215, 215, 215), (110, 110, 110))


def use_inks(name):
    global GREY, WHITE, UNLIT
    GREY, WHITE, UNLIT = THEMES[name][1:] if THEMES.get(name) else INKS.values()


def text_style(name):
    return lambda fn: TEXT_STYLES.setdefault(name, fn) and fn


def bar_style(name):
    return lambda fn: BAR_STYLES.setdefault(name, fn) and fn


# ---- background effects -------------------------------------------------
# Drawn behind everything. Add your own in styles.py with @effect("name").
EFFECTS = {}


def effect(name):
    return lambda fn: EFFECTS.setdefault(name, fn) and fn


@effect("off")
def no_effect(c, bands):
    pass


@effect("motes")
def motes(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    energy = sum(bands) / len(bands)
    for i in range(c.cols * c.rows // 45):
        x = (i * 73.7 + t * (1 + i % 4) + 6 * math.sin(t * 0.4 + i)) % w
        y = (i * 41.3 - t * (1.5 + i % 3) * (1 + energy)) % h
        c.dot(int(x), int(y), mix(x / w, 0.45))


@effect("rain")
def rainfall(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    for i in range(c.cols):
        x = (i * 37.9) % w
        y = (i * 53.3 + t * (45 + i % 5 * 9)) % h
        for tail in range(4):
            c.dot(int(x - tail * 0.4), int(y) - tail, mix(x / w, 0.9 - tail * 0.15))


@effect("snow")
def snow(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    for i in range(c.cols * c.rows // 16):
        x = (i * 61.7 + 5 * math.sin(t * 0.8 + i)) % w
        y = (i * 29.9 + t * (3 + i % 4)) % h
        shade = 120 + i % 3 * 35
        c.dot(int(x), int(y), (shade, shade, shade + 15))


@effect("stars")
def stars(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    for i in range(c.cols * c.rows // 18):
        x, y = int(i * 97.31) % w, int(i * i * 7.77 + i * 13) % h
        glow = 0.5 + 0.5 * math.sin(t * (0.7 + i % 5 * 0.3) + i)
        if glow > 0.25:
            c.dot(x, y, mix(x / w, glow * 0.8))
            if glow > 0.92 and i % 4 == 0:  # a brief sparkle
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    c.dot(x + dx, y + dy, mix(x / w, 0.5))


@effect("fireflies")
def fireflies(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    for i in range(30):
        glow = 0.35 + 0.65 * abs(math.sin(t * 0.9 + i * 2.1))
        for trail in range(5):
            then = t - trail * 0.18
            x = w * (0.5 + 0.47 * math.sin(then * (0.11 + i % 4 * 0.03) + i * 1.7))
            y = h * (0.5 + 0.45 * math.sin(then * (0.17 + i % 3 * 0.04) + i * 2.9))
            c.dot(int(x), int(y), mix(i / 29, glow * (1 - trail * 0.18)))
            if not trail:
                c.dot(int(x) + 1, int(y), mix(i / 29, glow))


@effect("bubbles")
def bubbles(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    for i in range(c.cols // 5):
        r = 2 + i % 4
        x = (i * 83.3) % w + 3 * math.sin(t + i)
        y = h - (i * 47.1 + t * (5 + i % 3 * 3)) % (h + 2 * r)
        for k in range(r * 6):
            angle = k * math.tau / (r * 6)
            c.dot(int(x + r * math.cos(angle)), int(y + r * math.sin(angle)), mix(x / w, 0.85))


@effect("ripples")
def ripples(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    loud = sum(bands[:8]) / 8  # the bass drives them
    for i in range(4):
        age = (t * 0.25 + i / 4) % 1
        r = age * max(w, h) * 0.6 * (1 + loud * 0.2)
        for k in range(int(r * 2)):
            angle = k * math.tau / max(1, int(r * 2))
            if k % 2 == 0:
                c.dot(int(w / 2 + r * math.cos(angle)), int(h / 2 + r * math.sin(angle)),
                      mix(age, 1 - age * 0.6))


@text_style("plain")
def plain_text(c, line):
    parts = wrap(line.text, c.cols - 6)
    for n, part in enumerate(parts):
        c.text(line.mid - len(parts) // 2 + n, part, mix(0.3), True)
    return len(parts) // 2 + 1


def big_style(c, line, move=lambda x, y: y, paint=None, face=None):
    big = big_text(line.text, c.cols * 2 - 8, max(0, line.height - 4) * 4, face)
    if not big:  # no Pillow, or the window is too small
        return plain_text(c, line)
    dots, bw, bh = big
    half = bh // 8 + 1
    rise = int(8 * (1 - min(1, line.age / 0.25)) ** 2)  # new lines slide up
    y0 = line.mid * 4 - bh // 2 + rise
    for key in [k for k in c.dots if line.mid - half <= k[1] <= line.mid + half]:
        del c.dots[key]  # clear motes behind the lyric
    if paint:
        dots = paint(dots, line.frac)
    for x, y, order in dots:
        c.dot(x + 4, move(x, y + y0), mix(x / bw) if order <= line.frac else UNLIT)
    return half


text_style("big")(big_style)


def yatra_face(text):
    """The logo's typeface, if it has the glyphs for this line."""
    path = os.path.join(HERE, "fonts", "YatraOne-Regular.ttf")
    covered = all(ord(c) < 0x180 or "\u0900" <= c <= "\u097f" or "\u2010" <= c <= "\u2027"
                  for c in text)
    return path if covered and os.path.exists(path) else None


@text_style("yatra")
def yatra_text(c, line):
    return big_style(c, line, face=yatra_face(line.text))


def wordmark(c, mid, fixed=False):
    """"lahar" lettered as in the logo. False if it can't be drawn."""
    face = yatra_face("lahar")
    big = face and big_text("lahar", min(c.cols * 2 - 8, 150), 60, face, (48, 19, -4))
    if not big:
        return False
    dots, bw, bh = big
    x0, y0 = c.cols - bw // 2, mid * 4 - bh // 2
    for key in [k for k in c.dots if abs(k[1] - mid) <= bh // 8 + 1]:
        del c.dots[key]
    # teal and marigold shadows under cream, like the logo
    colours = (mix(1), mix(0), WHITE) if fixed else ((15, 157, 148), (242, 106, 27), (255, 241, 208))
    for off, colour in zip((4, 2, 0), colours):
        for x, y, _ in dots:
            c.dot(x + x0 + off, y + y0 + off, colour)
    return True


@text_style("wave")
def wave_text(c, line):
    t = time.monotonic()
    return big_style(c, line, lambda x, y: y + int(2.5 * math.sin(x * 0.06 - t * 4))) + 1


@text_style("outline")
def outline_text(c, line):
    def edges(dots, frac):
        lit = {(x, y) for x, y, _ in dots}
        return [(x, y, o) for x, y, o in dots
                if not {(x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)} <= lit]
    return big_style(c, line, paint=edges)


@text_style("typewriter")
def typewriter_text(c, line):
    return big_style(c, line, paint=lambda dots, frac: [d for d in dots if d[2] <= frac])


def level(bands, u):
    """Interpolated band value, u from 0 (bass) to 1 (treble)."""
    u = max(0, min(1, u)) * (len(bands) - 1)
    i = min(int(u), len(bands) - 2)
    return bands[i] + (bands[i + 1] - bands[i]) * (u - i)


@bar_style("silk")
def silk(c, bands, mid):
    t, w, y0 = time.monotonic(), c.cols * 2, mid * 4
    for x in range(4, w - 4):
        v = level(bands, abs(x / w - 0.5) * 2)
        for layer, k in ((0, 1.0), (1, 0.55), (2, 0.3)):
            off = int(v * 22 * k * (0.75 + 0.25 * math.sin(x * 0.09 - t * 4 + layer * 2)))
            c.dot(x, y0 - off, mix(x / w, 1 - layer * 0.25))
            c.dot(x, y0 + off, mix(x / w, 0.6 - layer * 0.15))


@bar_style("bars")
def bars(c, bands, mid):
    w, floor = c.cols * 2, (mid + 3) * 4
    for x in range(4, w - 4):
        if x % 6 < 4:  # 4 dots of bar, 2 of gap
            v = level(bands, (x - x % 6) / w)
            for dy in range(max(1, int(v * 30))):
                c.dot(x, floor - dy, mix(x / w))


@bar_style("dots")
def peak_dots(c, bands, mid):
    w = c.cols * 2
    for x in range(4, w - 4, 4):
        off = int(level(bands, abs(x / w - 0.5) * 2) * 20)
        for y in (mid * 4 - off, mid * 4 + off):
            c.dot(x, y, mix(x / w))
            c.dot(x + 1, y, mix(x / w))


@bar_style("rain")
def rain(c, bands, mid):
    w = c.cols * 2
    for x in range(4, w - 4, 5):
        drop = int(level(bands, x / w) * 28)
        for dy in range(drop):
            c.dot(x, (mid - 3) * 4 + dy, mix(x / w, (dy + 1) / drop))


PEAKS = {}


@bar_style("peaks")
def falling_peaks(c, bands, mid):
    w, floor, now = c.cols * 2, (mid + 3) * 4, time.monotonic()
    for x in range(4, w - 8, 6):
        h = int(level(bands, x / w) * 28)
        top, then = PEAKS.get(x, (0, now))
        top = max(h, top - (now - then) * 18)  # caps fall 18 dots a second
        PEAKS[x] = top, now
        for dx in range(4):
            for dy in range(h):
                c.dot(x + dx, floor - dy, mix(x / w, 0.7))
            c.dot(x + dx, floor - int(top) - 2, mix(x / w))


@bar_style("ribbon")
def ribbon(c, bands, mid):
    t, w = time.monotonic(), c.cols * 2
    last = None
    for x in range(4, w - 4):
        y = mid * 4 + int(level(bands, x / w) * 18 * math.sin(x * 0.12 - t * 5))
        for yy in range(min(y, last or y), max(y, last or y) + 1):  # join the dots
            c.dot(x, yy, mix(x / w))
        last = y


@bar_style("off")
def no_bars(c, bands, mid):
    pass


# the edit presets' parts are ordinary styles, so each can be used by itself
for _preset in edit.PRESETS:
    text_style(_preset)(edit.TEXTS[_preset])
    _name, _draw = edit.EFFECT_NAMES[_preset]
    effect(_name)(functools.partial(_draw, mix=mix))


def load_user_styles():
    path = os.path.join(HERE, "styles.py")
    if not os.path.exists(path):
        return ""
    try:
        with open(path) as f:
            exec(compile(f.read(), path, "exec"), globals())
        return ""
    except Exception as e:
        return f"styles.py: {e}"


DEFAULTS = {"theme": "cover", "text": "yatra", "bars": "silk",
            "video": "off", "brightness": "40%", "view": "lyrics", "background": "none", "picture": "per song", "lyrics": "auto", "preload": True, "autoplay": False, "effect": "motes", "neighbours": True, "progress": True, "hints": True, "simple": False, "dj": False, "edit": "off"}
MENU = (("simple", "Simple mode"), ("theme", "Theme"), ("view", "Centre"), ("text", "Lyric style"), ("bars", "Spectrum"),
        ("lyrics", "Lyrics from"),
        ("effect", "Effect"), ("dj", "DJ mode"), ("background", "Background image"), ("picture", "Picture"),
        ("video", "Background video"), ("brightness", "Background brightness"),
        ("preload", "Preload next song"), ("autoplay", "Autoplay new songs"), ("neighbours", "Previous / next line"),
        ("progress", "Progress bar"), ("hints", "Key hints"),
        ("edit", "Edit mode"), (None, "Reset to defaults"))


def picture_names():
    """The image files in backgrounds/."""
    try:
        return sorted(f for f in os.listdir(os.path.join(HERE, "backgrounds"))
                      if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")))
    except OSError:
        return []


def add_picture(path):
    """Copy one of your images into backgrounds/. Returns the name it got."""
    path = os.path.expanduser(path.strip().strip("'\""))
    stem, ext = os.path.splitext(os.path.basename(path))
    if ext.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
        raise ValueError("use a .jpg, .png or .webp image")
    if Image:
        with Image.open(path) as img:
            img.verify()
    folder = os.path.join(HERE, "backgrounds")
    os.makedirs(folder, exist_ok=True)
    name, n = stem + ext, 2
    while os.path.exists(os.path.join(folder, name)):
        name, n = f"{stem} {n}{ext}", n + 1
    shutil.copyfile(path, os.path.join(folder, name))
    return name


# the edit presets' styles are listed last and shown in their own colour
EDIT_STYLES = {"text": set(edit.TEXTS),
               "effect": {name for name, _ in edit.EFFECT_NAMES.values()}}
EDIT_INK = (240, 170, 80)


def options(key):
    if key == "edit":
        return ["off", *edit.PRESETS]
    if key == "picture":
        return ["per song", *picture_names()]
    tables = {"view": ("lyrics", "circle", "nothing"), "lyrics": PROVIDERS, "theme": THEMES, "effect": EFFECTS, "background": ("none", "album art", "generative", "pictures", *edit.PRESETS), "text": TEXT_STYLES, "bars": BAR_STYLES,
              "video": ("off", "same upload", "music video"),
              "brightness": ("25%", "40%", "60%")}
    names = list(tables[key]) if key in tables else [True, False]
    if key in EDIT_STYLES:  # stable sort, so the rest keep their order
        names.sort(key=EDIT_STYLES[key].__contains__)
    return names


# starting settings that ship with lahar; yours are saved in state.json
DEFAULT_STATE = os.path.join(HERE, "state.default.json")


class Styles:
    def __init__(self, text=None, bars=None, error="", theme=None):
        self.path = os.path.join(HERE, "state.json")
        self.choice, self.error = dict(DEFAULTS), error
        self.row = None  # selected menu row, None while the menu is closed
        self.load(DEFAULT_STATE)
        self.load(self.path)  # your own settings win
        for key, value in (("text", text), ("bars", bars), ("theme", theme)):
            if value:
                self.choice[key] = value

    def load(self, path):
        try:
            with open(path, encoding="utf-8") as f:
                saved = json.load(f)
            # ignore unknown keys and values, e.g. a style you have since removed
            self.choice.update({k: v for k, v in saved.items()
                                if k in DEFAULTS and v in options(k)})
            if saved.get("motes") is False and "effect" not in saved:  # older setting
                self.choice["effect"] = "off"
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def save(self):
        try:
            with open(self.path, "w") as f:
                json.dump(self.choice, f)
        except OSError as e:
            self.error = f"couldn't save settings: {e}"

    def cycle(self, key, step=1):
        names = options(key)
        cur = self.choice[key]
        self.choice[key] = names[(names.index(cur) + step) % len(names) if cur in names else 0]
        self.error = ""
        self.save()

    def reset(self):
        self.choice, self.error = dict(DEFAULTS), ""
        self.load(DEFAULT_STATE)
        self.save()

    def key(self, k):
        """Handle one key press while the menu is open."""
        name = MENU[self.row][0]
        if k in (",", "q", "\x1b"):
            self.row = None
        elif k in ("\x1b[A", "k"):
            self.row = (self.row - 1) % len(MENU)
        elif k in ("\x1b[B", "j"):
            self.row = (self.row + 1) % len(MENU)
        elif name and k in ("\x1b[C", "l", "\r", "\n", " "):
            self.cycle(name)
        elif name and k in ("\x1b[D", "h"):
            self.cycle(name, -1)
        elif not name and k in ("\r", "\n", " "):
            self.reset()

    def draw(self, kind, table, default, *args):
        """Run the chosen style; a broken one falls back instead of crashing."""
        try:
            return table.get(self.choice[kind], table[default])(*args)
        except Exception as e:
            self.error = f"{self.choice[kind]}: {e}"
            return table[default](*args)


# ---- queue and playlists ------------------------------------------------
# A playlist is a text file in playlists/, one "Artist - Title" per line.
def playlist_dir():
    return os.path.join(HERE, "playlists")


def playlist_names():
    try:
        return sorted(f[:-4] for f in os.listdir(playlist_dir()) if f.endswith(".txt"))
    except OSError:
        return []


def load_playlist(name):
    with open(os.path.join(playlist_dir(), name + ".txt"), encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not l.startswith("#")]


def playlist_path(name):
    return os.path.join(playlist_dir(), name + ".txt")


def safe_name(name):
    return re.sub(r"[^\w .-]", "_", name).strip(" .") or "playlist"


def write_playlist(name, songs):
    """Replace a playlist's songs, keeping any # comment lines."""
    path = playlist_path(name)
    with open(path, encoding="utf-8") as f:
        notes = [l.rstrip("\n") for l in f if l.startswith("#")]
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.writelines(line + "\n" for line in notes + songs)
    os.replace(path + ".tmp", path)  # a crash can't leave half a playlist


def save_playlist(name, songs):
    """Returns the name used. Never overwrites an existing playlist."""
    base = safe_name(name)
    os.makedirs(playlist_dir(), exist_ok=True)
    name, n = base, 2
    while os.path.exists(os.path.join(playlist_dir(), name + ".txt")):
        name, n = f"{base} {n}", n + 1
    with open(os.path.join(playlist_dir(), name + ".txt"), "w", encoding="utf-8") as f:
        f.writelines(song + "\n" for song in songs)
    return name


def import_playlist(path, name=None):
    """Import a Spotify CSV export (e.g. from Exportify) or a plain list."""
    path = os.path.expanduser(path.strip().strip("'\""))  # dragged-in paths are quoted
    with open(path, encoding="utf-8-sig", newline="") as f:
        if path.lower().endswith(".csv"):
            rows = csv.DictReader(f)
            keys = {k.strip().lower(): k for k in rows.fieldnames or []}
            title = keys.get("track name")
            artist = keys.get("artist name(s)") or keys.get("artist name")
            length = keys.get("track duration (ms)") or keys.get("duration (ms)")
            if not title:
                raise ValueError("no 'Track Name' column in this CSV")
            songs = []
            for row in rows:
                who = ", ".join((row.get(artist) or "").split(";"))
                what = (row[title] or "").strip()
                if what:
                    song = f"{who} - {what}" if who else what
                    ms = (row.get(length) or "").strip()
                    if ms.isdigit():
                        sec = round(int(ms) / 1000)
                        song += f" [{sec // 60}:{sec % 60:02d}]"
                    songs.append(song)
        else:
            songs = [l.strip() for l in f if l.strip() and not l.startswith("#")]
    if not songs:
        raise ValueError("no songs found")
    name = save_playlist(name or os.path.splitext(os.path.basename(path))[0], songs)
    return name, len(songs)


class Library:
    """The queue, the list panels, and short status messages."""

    def __init__(self, play):
        self.play, self.queue = play, []
        self.downloads = Downloader()
        self.agreed, self.wanted = False, None  # download confirmation
        self.history = []  # what played before, newest last
        self.view, self.row = None, 0  # None, "queue", "lists", "songs" or "pick"
        self.name, self.songs = "", []  # the playlist open in "songs"
        self.current, self.pending, self.back = "", "", None  # for "pick"
        self.doomed = None  # playlist waiting for a second x
        self.hits, self.searching, self.found = [], None, ""
        self.auto = None  # the queue line autoplay put there
        self.taste, self.autoplay, self.tab = None, None, 0  # for the taste panel
        self.cached = None, []
        self.message, self.until = "", 0
        self.credit_until = 0  # easter egg

    def say(self, message):
        self.message, self.until = message, time.monotonic() + 4

    def open(self, view, row=0):
        self.view, self.row, self.doomed = view, row, None

    def next(self):
        if not self.queue:
            return self.say("the queue is empty")
        if not self.play(self.queue[0]):
            return self.say("playing needs mpv and yt-dlp")
        self.queue.pop(0)

    def drop_auto(self):
        if self.auto in self.queue:
            self.queue.remove(self.auto)
        self.auto = None

    def add(self, songs, busy):
        self.drop_auto()
        self.queue += songs
        if not busy:
            self.next()

    def search(self, text):
        self.stop_search()
        self.hits = []
        if not shutil.which("yt-dlp"):
            return self.say("searching needs yt-dlp")
        self.found = tempfile.NamedTemporaryFile("r", suffix=".json", delete=False).name
        with open(self.found, "w") as out:
            self.searching = start_search(text, out, 10)
        self.open("results")

    def tick(self):
        """Collect the search results when they arrive."""
        if not self.searching or self.searching.poll() is None:
            return
        try:
            with open(self.found) as f:
                self.hits = [h for h in json.load(f)["entries"] if h and h.get("url")]
        except (OSError, ValueError, KeyError, TypeError):
            self.say("search failed")
        self.stop_search()

    def stop_search(self):
        if self.searching and self.searching.poll() is None:
            self.searching.kill()
            self.searching.wait()
        if self.found and os.path.exists(self.found):
            os.unlink(self.found)
        self.searching, self.found = None, ""

    def taste_rows(self):
        """(what it is about, label, value) for the open tab of the taste panel."""
        # drawn every frame, so only work it out again when something changes
        key = (self.tab, self.taste.db.total_changes, self.autoplay.why)
        if key != self.cached[0]:
            self.cached = key, self.build_taste_rows()
        return self.cached[1]

    def build_taste_rows(self):
        if self.tab == 1:
            return self.taste.artists()
        if self.tab == 2:
            return self.taste.history()
        rows = [(None, label, value) for label, value in self.taste.overview()]
        if self.autoplay.why:
            parts = self.autoplay.why.split(", ")
            rows += [(None, "why this song:" if i == 0 else "  and", part)
                     for i, part in enumerate(parts)]
        return rows + [(None, label, value) for label, value in self.taste.model_rows()]

    def taste_key(self, k, chosen, doomed):
        if k in ("\x1b[C", "\x1b[D", "\t", "h"):
            self.tab = (self.tab + (-1 if k in ("\x1b[D", "h") else 1)) % 3
            self.row = 0
        elif k == "P":
            self.taste.toggle_pause()
            self.say("learning paused" if self.taste.paused else "learning again")
        elif k == "w":
            try:
                self.say(f"saved {self.taste.export()}")
            except OSError as e:
                self.say(f"couldn't export: {e}")
        elif k == "R":
            if doomed != "everything":
                self.doomed = "everything"
                self.say("press R again to erase all it knows about you")
            else:
                self.taste.reset()
                self.autoplay.why = ""
                self.say("erased")
        elif self.tab and chosen:
            about = chosen[0]
            if k == "x":
                if doomed != about:
                    self.doomed = about
                    self.say(f"press x again to forget '{chosen[1]}'")
                else:
                    (self.taste.forget_artist if self.tab == 1 else self.taste.forget_song)(about)
                    self.say(f"forgot '{chosen[1]}'")
            elif self.tab == 1 and k in ("m", "v"):
                self.taste.set_mark(about, 1 if k == "m" else -1)
                order = [r[0] for r in self.taste.artists()]
                self.row = order.index(about)  # follow it to its new place

    def rows(self):
        if self.view == "help":
            return HELP
        if self.view == "taste":
            return self.taste_rows()
        if self.view == "results":
            return [result_line(h) for h in self.hits]
        if self.view == "queue":
            return self.queue
        return self.songs if self.view == "songs" else playlist_names()

    def show(self, name):
        try:
            self.songs = load_playlist(name)
        except (OSError, ValueError) as e:
            return self.say(f"couldn't open playlist: {e}")
        self.name = name
        self.open("songs")

    def pick(self, song):
        """Ask which playlist to put a song in."""
        if not song:
            return self.say("nothing is playing")
        if self.view != "pick":
            self.back = (self.view, self.row)
        self.pending = song
        self.open("pick")

    def done_picking(self):
        self.open(*self.back)

    def put(self, name, song):
        try:
            songs = load_playlist(name)
            if song in songs:
                return self.say(f"already in '{name}'")
            write_playlist(name, songs + [song])
        except (OSError, ValueError) as e:
            return self.say(f"couldn't add: {e}")
        if name == self.name:
            self.songs = songs + [song]
        self.say(f"added to '{name}'")

    def download(self, line, alias=""):
        """Start a download, or return the confirmation prompt that has to come first."""
        if not self.agreed and not os.path.exists(split_song(line)[0]):
            self.wanted = (line, alias)
            return AGREE
        self.say(self.downloads.start(line, alias))

    def open_music(self, path):
        """Play a file or folder of your own now; the rest goes to the front of the queue."""
        songs = local_songs(path)
        if not songs:
            return self.say("no music files found there")
        self.drop_auto()
        if not self.play(songs[0]):
            return self.say("playing your files needs mpv")
        self.queue[:0] = songs[1:]
        self.say(f"playing {len(songs)} of your songs")

    def submit(self, prompt, text, busy):
        """Act on a finished text prompt."""
        if not text:
            return
        try:
            if prompt == AGREE:
                if agreed_to(text):
                    self.agreed = True
                    self.download(*self.wanted)
                else:
                    self.say("not downloaded: type I ACCEPT to agree")
            elif prompt == "file or folder":
                self.open_music(text)
            elif prompt == "search":
                self.search(text)
            elif prompt == "play":
                if not self.play(text):
                    self.say("playing needs mpv and yt-dlp")
            elif prompt == "add":
                self.say(f"queued: {text}")
                self.add([text], busy)
            elif prompt == "import":
                name, n = import_playlist(text)
                self.say(f"imported {n} songs into '{name}'")
                self.open("lists")
            elif prompt == "save as":
                self.say(f"saved '{save_playlist(text, self.queue)}'")
            elif prompt == "new playlist":
                adding = self.view == "pick"
                name = save_playlist(text, [self.pending] if adding else [])
                self.say(f"created '{name}'")
                if adding:
                    self.done_picking()
                else:
                    self.show(name)
            elif prompt == "add song":
                self.put(self.name, text)
            elif prompt == "rename":
                old, new = playlist_names()[self.row], safe_name(text)
                if os.path.exists(playlist_path(new)):
                    return self.say(f"'{new}' already exists")
                os.rename(playlist_path(old), playlist_path(new))
                self.open("lists", playlist_names().index(new))
        except (OSError, ValueError, IndexError, csv.Error) as e:
            self.say(f"{prompt} failed: {e}")

    def key(self, k, busy):
        """Handle a key in an open panel. Returns a prompt to start, or None."""
        rows = self.rows()
        chosen = rows[self.row] if self.row < len(rows) else None
        enter = k in ("\r", "\n")
        doomed, self.doomed = self.doomed, None
        if k in ("q", "\x1b") or k == {"queue": "u", "lists": "p", "taste": "i", "help": "?"}.get(self.view):
            if self.view == "pick":
                self.done_picking()
            elif self.view == "songs":
                self.open("lists")
            else:
                self.stop_search()
                self.view = None
        elif k in ("\x1b[A", "k"):
            self.row -= 1
        elif k in ("\x1b[B", "j"):
            self.row += 1
        elif self.view == "help":
            pass
        elif self.view == "taste":
            self.taste_key(k, chosen, doomed)
        elif self.view == "pick":
            if k == "n":
                return "new playlist"
            if enter and chosen:
                self.put(chosen, self.pending)
                self.done_picking()
        elif self.view == "results":
            if k == "f":
                return "search"
            if chosen and enter:
                if self.play(chosen):
                    self.view = None
                else:
                    self.say("playing needs mpv and yt-dlp")
            elif chosen and k in ("a", "e"):
                self.say(f"queued: {name_of(chosen)}")
                self.add([chosen], busy)
            elif chosen and k == "+":
                self.pick(chosen)
            elif chosen and k == "d":
                return self.download(chosen)
        elif self.view == "lists":
            if k == "i":
                return "import"
            if k == "n":
                return "new playlist"
            if not chosen:
                return
            if k == "r":
                return "rename"
            if k in ("o", "\x1b[C"):
                self.show(chosen)
            elif k == "x":
                if doomed != chosen:
                    self.doomed = chosen
                    self.say(f"press x again to delete '{chosen}'")
                else:
                    try:
                        os.remove(playlist_path(chosen))
                        self.say(f"deleted '{chosen}'")
                    except OSError as e:
                        self.say(f"couldn't delete: {e}")
            elif enter or k in ("e", "z"):
                try:
                    songs = load_playlist(chosen)
                except (OSError, ValueError) as e:
                    return self.say(f"couldn't open playlist: {e}")
                if not songs:
                    return self.say("that playlist is empty")
                if k == "z":
                    random.shuffle(songs)
                if k == "e":
                    self.say(f"queued {len(songs)} songs")
                    self.add(songs, busy)
                else:  # replace the queue and start now
                    self.queue = songs
                    self.next()
                    self.view = None
        else:  # a list of songs: the queue, or one playlist
            saved = self.view == "songs"
            if k in ("\x1b[D", "h") and saved:
                self.open("lists")
            elif k == "a":
                return "add song" if saved else "add"
            elif k == "w" and not saved and rows:
                return "save as"
            elif k == "+" and chosen:
                self.pick(chosen)
            elif k == "e" and saved and chosen:
                self.say(f"queued: {chosen}")
                self.add([chosen], busy)
            elif k == "c" and not saved:
                self.queue.clear()
            elif k == "z" and not saved:
                random.shuffle(self.queue)
            elif enter and chosen:
                if not self.play(chosen):
                    self.say("playing needs mpv and yt-dlp")
                elif saved:  # carry on through the rest of the playlist
                    self.queue = rows[self.row + 1:]
                else:
                    self.queue.pop(self.row)
            elif k in ("d", "J", "K") and chosen:
                new, row = list(rows), self.row
                if k == "d":
                    del new[row]
                else:
                    other = row + (1 if k == "J" else -1)
                    if not 0 <= other < len(new):
                        return
                    new[row], new[other] = new[other], new[row]
                    row = other
                if saved:
                    try:
                        write_playlist(self.name, new)
                    except OSError as e:
                        return self.say(f"couldn't save playlist: {e}")
                    self.songs = new
                else:
                    self.queue = new
                self.row = row
        self.row = max(0, min(self.row, len(self.rows()) - 1))



def result_line(hit):
    """A search result as a queue line that remembers which video it was."""
    title = " ".join((hit.get("title") or "untitled").split())
    sec = int(hit.get("duration") or 0)
    length = f" [{sec // 60}:{sec % 60:02d}]" if sec else ""
    return f"{title}{length} <{hit['url']}>"


def fit(s, cols):
    if width(s) <= cols:
        return s
    while s and width(s) > cols - 1:
        s = s[:-1]
    return s + "…"


def draw_panel(c, title, rows, selected, footer, empty="", swatch=False, inks={}):
    """A boxed, scrolling list. rows are (label, value) pairs."""
    w = min(56, c.cols)
    extra = 4 + len(footer) + swatch
    shown = max(1, min(len(rows), c.rows - extra - 2, 14)) if rows else 1
    first = max(0, min(selected - shown // 2, len(rows) - shown))
    h = shown + extra
    x0, y0 = (c.cols - w) // 2, max(0, (c.rows - h) // 2)

    def put(x, y, s, colour, bold=False):
        if not 0 <= y < c.rows:
            return
        for ch in s:
            n = cw(ch)
            if not n:  # vowel signs and accents join the character before
                if x > 0:
                    px = x - 2 if c.cells[y][x - 1][0] == "" else x - 1
                    prev, col, bo = c.cells[y][px]
                    c.cells[y][px] = (prev + ch, col, bo)
                continue
            if x + n > min(c.cols, x0 + w):
                break
            c.cells[y][x] = (ch, colour, bold)
            if n == 2:
                c.cells[y][x + 1] = ("", colour, bold)
            x += n

    for y in range(y0, min(c.rows, y0 + h)):
        # don't leave half of a wide character poking into the panel
        if x0 and width(c.cells[y][x0 - 1][0]) == 2:
            c.cells[y][x0 - 1] = (" ", None, False)
        if x0 + w < c.cols and c.cells[y][x0 + w][0] == "":
            c.cells[y][x0 + w] = (" ", None, False)
        for x in range(x0, x0 + w):
            c.dots.pop((x, y), None)
            c.solid.add((x, y))
        edge = "╭╮" if y == y0 else "╰╯" if y == y0 + h - 1 else "││"
        put(x0, y, edge[0] + ("─" if edge != "││" else " ") * (w - 2) + edge[1], GREY)
    put(x0 + 3, y0, f" {title} ", mix(0.5), True)
    if not rows:
        put(x0 + 4, y0 + 2, empty, GREY)
    for n in range(min(shown, len(rows))):
        i = first + n
        label, value = rows[i]
        on, y = i == selected, y0 + 2 + n
        value = f"‹ {value} ›" if on and value else f"{value}  " if value else ""
        label = fit(label, w - 8 - width(value))
        put(x0 + 2, y, ("› " if on else "  ") + label, mix(0) if on else WHITE, on)
        put(x0 + w - 3 - width(value), y, value, inks.get(i, mix(1) if on else GREY), on)
    y = y0 + shown + 3
    if swatch:  # the colours in use
        for n in range(w - 8):
            put(x0 + 4 + n, y, "━", mix(n / (w - 9)))
        y += 1
    for n, text in enumerate(footer):
        put(x0 + 3, y + n, text, EDIT_INK if text.startswith("!") else GREY)


def draw_library(c, lib):
    listed = [] if lib.view == "taste" else lib.rows()  # taste rows aren't song lines
    songs = [] if lib.view == "help" else [
        (f"{n}. {'✓ ' if lib.downloads.saved(song) else ''}{label(song)}", "")
        for n, song in enumerate(listed, 1)]
    names = [(name, "") for name in playlist_names()]
    if lib.view == "help":
        draw_panel(c, "keys", [(f"{k:<7}{what}", "") for k, what in HELP], lib.row,
                   ["↑↓ scroll   esc close"])
    elif lib.view == "taste":
        rows = [(label, value) for _, label, value in lib.rows()]
        tab = ("your taste", "artists", "history")[lib.tab]
        keys = ("P pause  w export  R erase all", "m more  v less  x forget  P pause",
                "x forget  w export  R erase all")[lib.tab]
        draw_panel(c, f"{tab}  {lib.tab + 1}/3", rows, lib.row, ["←→ switch  i close", keys],
                   "nothing recorded yet")
    elif lib.view == "results":
        draw_panel(c, "search results", songs, lib.row,
                   ["enter play  a queue  + to playlist", "d download  f search again  esc close"],
                   "searching…" if lib.searching else "nothing found, press f to try again")
    elif lib.view == "queue":
        draw_panel(c, f"queue ({len(songs)})", songs, lib.row,
                   ["enter play  d remove  J/K reorder", "a add  + to playlist  w save all",
                    "z shuffle  c clear  esc close"], "empty, press a to add a song")
    elif lib.view == "songs":
        draw_panel(c, fit(lib.name, 30), songs, lib.row,
                   ["enter play from here  e queue", "a add  d remove  J/K reorder",
                    "+ copy to playlist  esc back"], "empty, press a to add a song")
    elif lib.view == "pick":
        draw_panel(c, "add to playlist", names, lib.row,
                   [fit(show_song(lib.pending), min(50, c.cols - 6)), "enter add  n new  esc cancel"],
                   "none yet, press n to make one")
    elif lib.view == "lists":
        draw_panel(c, "playlists", names, lib.row,
                   ["enter play  z shuffle  e queue  o open",
                    "n new  r rename  x delete", "i import Spotify CSV  esc close"],
                   "none yet, press n to make one")


ROUND = {}  # (cover address, size) -> the round image and its bytes


def round_cover(url, img, size):
    """The middle square of a cover, cut into a circle, as (RGBA image, bytes)."""
    if (url, size) not in ROUND:
        from PIL import ImageDraw, ImageOps
        art = ImageOps.fit(img, (size, size), Image.LANCZOS).convert("RGBA")
        mask = Image.new("L", (size * 4, size * 4), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
        art.putalpha(mask.resize((size, size), Image.LANCZOS))  # smooth edge
        if len(ROUND) >= 8:
            ROUND.clear()
        ROUND[url, size] = art, art.tobytes()
    return ROUND[url, size]


def draw_circle(c, st, bands, covers, layer):
    """A ring of spectrum spokes around the album art.
    Returns the escape codes for kitty, if it is drawing the art."""
    space = c.rows - 8  # between the title and the progress bar
    radius = min(space * 2, c.cols - 2)  # in dots, which are square
    high = max(2, int(radius * 0.62) // 2)  # the art, in cells
    wide = high * 2
    x0, y0 = (c.cols - wide) // 2, max(0, 3 + (space - high) // 2)
    cx, cy = x0 * 2 + wide - 0.5, y0 * 4 + high * 2 - 0.5
    inner = high * 2 + 3
    for n in range(96):
        angle = 2 * math.pi * n / 96
        u = 1 - abs(n / 48 - 1)  # both halves match: low at the top, high below
        reach = 1 + level(bands, u) * max(0, radius - inner)
        for step in range(int(reach) + 1):
            r = inner + step
            c.dot(round(cx + r * math.sin(angle)), round(cy - r * math.cos(angle)), mix(u))
    url = (st or {}).get("art") or ""
    img = covers.images.get(url) if covers else None
    if not img:
        c.text(y0 + high // 2, "♪", mix(0.5), True)
        return layer.draw(None, 0, 0) if layer else ""
    if layer:
        return layer.draw((round_cover(url, img, 480)[1], 480, 480), wide, high, (x0, y0))
    art = round_cover(url, img, wide)[0].load()  # one pixel per half cell
    for y in range(high):
        for x in range(wide):
            top, low = art[x, y * 2], art[x, y * 2 + 1]
            if 0 <= x0 + x < c.cols and 0 <= y0 + y < c.rows:
                c.art[x0 + x, y0 + y] = tuple(p[:3] if p[3] > 127 else None for p in (top, low))
    return ""


def draw_menu(c, styles):
    rows, inks = [], {}
    for key, label in MENU:
        v = styles.choice[key] if key else ""
        v = ("on" if v else "off") if isinstance(v, bool) else os.path.splitext(v)[0][:14]
        if key in EDIT_STYLES and styles.choice[key] in EDIT_STYLES[key]:
            inks[len(rows)] = EDIT_INK
        rows.append((label, v))
    warning = ""  # kept as a blank line otherwise, so the panel doesn't jump
    key = MENU[styles.row][0]
    if key in EDIT_STYLES and styles.choice[key] in EDIT_STYLES[key]:
        value = styles.choice[key]
        preset = value if key == "text" else next(
            p for p, (name, _) in edit.EFFECT_NAMES.items() if name == value)
        warning = f"! edit mode style, made for the {preset} preset"
    draw_panel(c, "settings", rows, styles.row, [warning, "↑↓ move   ←→ change   esc close"], swatch=True,
               inks=inks)


def current_line(lines, synced, st, offset, mid, height):
    """The index of the line being sung, and what a text style needs to draw it."""
    pos, dur = st["pos"] + offset, st["dur"]
    i, frac = 0, 0.0
    if lines and synced:
        i = sum(t <= pos for t, _ in lines) - 1
        if i >= 0:
            start = lines[i][0]
            end = lines[i + 1][0] if i + 1 < len(lines) else (dur or start + 5)
            span = min(end - start, 1 + 0.09 * len(lines[i][1]))
            frac = max(0, min(1, (pos - start) / max(span, 0.1)))
    elif lines and dur:
        i, frac = min(len(lines) - 1, max(0, int(pos / dur * len(lines)))), 1.0
    now = lines[i][1] if lines and i >= 0 and lines[i][1] else "♪"
    age = pos - lines[i][0] if synced and lines and i >= 0 else 1
    return i, SimpleNamespace(text=now, frac=frac, age=max(0, age), mid=mid, height=height)


def draw_credit(c):
    """Easter egg: "made by Sarang" across the middle."""
    text = "made by Sarang"
    mid = c.rows // 2
    face = yatra_face(text)
    big = face and big_text(text, max(1, c.cols * 2 - 8), 40, face, (36, 15, -3))
    half = big[2] // 8 + 1 if big else 1
    for y in range(mid - half, mid + half + 1):  # clear a band behind it
        for key in [k for k in c.dots if k[1] == y]:
            del c.dots[key]
        if 0 <= y < c.rows:
            c.text(y, " " * c.cols, WHITE)
    if not big:
        c.text(mid, text, mix(0), True)
        return
    dots, bw, bh = big
    x0, y0 = c.cols - bw // 2, mid * 4 - bh // 2
    for x, y, _ in dots:
        c.dot(x + x0, y + y0, mix(x / max(1, bw)))


def draw_overlays(c, styles, lib, typing, prompt, hint, grey):
    """Panels, messages, and the search prompt or key hints."""
    cols, rows = c.cols, c.rows
    if time.monotonic() < lib.credit_until:
        draw_credit(c)
    if lib.view:
        draw_library(c, lib)
    if styles.row is not None:
        draw_menu(c, styles)
    if styles.error:
        c.text(0, styles.error[:cols], (240, 130, 130))
    elif time.monotonic() < lib.until:
        c.text(0, fit(lib.message, cols), mix(1))
    elif lib.downloads.jobs:
        c.text(0, fit(lib.downloads.status(), cols), mix(1))
    elif styles.choice["background"] == "pictures" and not picture_names():
        c.text(0, fit("no pictures yet: lahar --add-picture FILE", cols), grey)
    if typing is not None and prompt == AGREE:
        draw_panel(c, "before you download", [(line, "") for line in NOTICE], -1,
                   ["enter confirm   esc cancel"])
    if typing is None:
        if hint:
            c.text(rows - 1, fit(hint, cols), grey)
    else:
        c.text(rows - 1, f"{prompt} › {typing[-max(1, cols - len(prompt) - 5):]}█", mix(0), True)


def render_simple(st, lyr, offset, typing, styles, lib, prompt):
    """Title, lyrics and time in ordinary text. Nothing moves but the words."""
    cols, rows = shutil.get_terminal_size()
    c = Canvas(cols, rows)
    use_inks(styles.choice["theme"])
    grey, white = GREY, WHITE
    mid = rows // 2

    if not st:
        c.text(mid, "nothing playing, press / to pick a song", grey)
    else:
        title = clean(st["title"])
        if st.get("artist"):
            title = f"{st['artist']} · {title}"
        c.text(1, wrap(title, max(1, cols - 4))[0], mix(0.5), True)
        if st.get("loading"):
            c.text(mid, "loading...", grey)
        elif lyr is None:
            c.text(mid, "fetching lyrics...", grey)
        else:
            lines, synced, note = lyr
            c.text(2, note, grey)
            i, line = current_line(lines, synced, st, offset, mid, rows - 7)
            half = plain_text(c, line)
            if styles.choice["neighbours"]:
                for y, j, colour in ((mid - half - 1, i - 1, grey), (mid + half + 1, i + 1, white)):
                    if 0 <= j < len(lines) and 3 <= y < rows - 3:
                        c.text(y, wrap(lines[j][1], max(1, cols - 6))[0], colour)
        if not st.get("loading") and styles.choice["progress"]:
            status = f"{fmt(st['pos'])} / {fmt(st['dur'])}"
            if st["paused"]:
                status += " · paused"
            if offset:
                status += f" · offset {offset:+.1f}s"
            c.text(rows - 3, status, grey)

    hint = "? help  / play  space pause  d download  m full view  , settings  q quit" if styles.choice["hints"] else ""
    draw_overlays(c, styles, lib, typing, prompt, hint, grey)
    sys.stdout.write("\x1b[?2026h\x1b[H" + c.output() + "\x1b[?2026l")
    sys.stdout.flush()


def render(st, lyr, offset, typing, bands, styles, lib, prompt, video=None, picture=None, covers=None, art=None, cover_layer=None, hype=0):
    cols, rows = shutil.get_terminal_size()
    c = Canvas(cols, rows)
    c.bands = bands
    use_inks(styles.choice["theme"])
    if styles.choice["background"] != "none" or (st and styles.choice["video"] != "off"):  # readable greys
        global GREY, UNLIT
        GREY, UNLIT = (tuple((a + 2 * b) // 3 for a, b in zip(ink, WHITE)) for ink in (GREY, UNLIT))
    grey, white = GREY, WHITE
    fixed = bool(THEMES.get(styles.choice["theme"]))
    # edit mode takes over the screen, leaving your other choices as they were
    preset = styles.choice["edit"]
    editing = bool(preset != "off" and st and not st.get("loading") and lyr)
    if editing:
        EFFECTS[edit.EFFECT_NAMES[preset][0]](c, bands)
    else:
        styles.draw("effect", EFFECTS, "motes", c, bands)
    if hype:
        hype_effects(c, bands, hype)
        bands = [min(1, v * (1 + 0.4 * hype)) for v in bands]
    view, round_art = styles.choice["view"], ""
    if editing:
        view = "edit"
    if view != "circle" or not st or st.get("loading"):
        round_art = cover_layer.draw(None, 0, 0) if cover_layer else ""
    if not editing and (view != "circle" or not st or st.get("loading")):
        styles.draw("bars", BAR_STYLES, "silk", c, bands, rows - 7)
    top_h = rows - 13  # lyric area between header and spectrum
    mid = 3 + top_h // 2

    if editing:
        lines, synced, _ = lyr
        i, line = current_line(lines, synced, st, offset, rows // 2, rows)
        TEXT_STYLES[preset](c, line)
        if len(line.text.split()) > 1 and preset != "romance":  # the whole line, to read
            c.text(rows - max(2, rows // 9) - 2, line.text[:max(1, cols - 8)], (225, 225, 235))
        title = clean(st["title"])
        if st.get("artist"):
            title = f"{st['artist']} · {title}"
        if st.get("paused"):
            title = "paused · " + title
        edit.letterbox(c, title, mix)
    elif not st:
        below = mid + 9 if wordmark(c, mid - 1, fixed) else mid
        c.text(below, "nothing playing, press / to pick a song", grey)
    else:
        title = clean(st["title"])
        if st.get("artist"):
            title = f"{st['artist']} · {title}"
        c.text(1, "♪  " + wrap(title, cols - 8)[0], mix(0.5), True)
        if st.get("loading"):
            below = mid + 9 if wordmark(c, mid - 1, fixed) else mid
            c.text(below, "loading" + "." * (int(time.time() * 3) % 4), grey)
        elif view == "circle":
            round_art = draw_circle(c, st, bands, covers, cover_layer)
        elif view == "nothing":
            pass
        elif lyr is None:
            c.text(mid, "fetching lyrics...", grey)
        else:
            lines, synced, note = lyr
            c.text(2, note, grey)
            i, line = current_line(lines, synced, st, offset, mid, top_h)
            half = styles.draw("text", TEXT_STYLES, "yatra", c, line) or 1
            for y, j, colour in ((mid - half - 1, i - 1, grey), (mid + half + 1, i + 1, white)):
                if styles.choice["neighbours"] and 0 <= j < len(lines) and 3 <= y < rows - 9:
                    c.text(y, wrap(lines[j][1], cols - 6)[0], colour)

        if not st.get("loading") and styles.choice["progress"]:
            bar_w = max(10, min(cols - 16, 60))
            done = int(bar_w * min(1, st["pos"] / st["dur"])) if st["dur"] else 0
            left, right = fmt(st["pos"]), fmt(st["dur"])
            x0 = max(0, (cols - bar_w) // 2)
            c.text(rows - 3, f"{left} {'─' * bar_w} {right}", grey)
            x0 = max(0, (cols - (bar_w + len(left) + len(right) + 2)) // 2) + len(left) + 1
            for n in range(min(done, cols - x0)):
                c.cells[rows - 3][x0 + n] = ("━", mix(n / bar_w), False)
            info = ("paused · " if st["paused"] else "") + st["source"]
            if offset:
                info += f" · offset {offset:+.1f}s"
            c.text(rows - 2, info, grey)

    hint = ""
    if styles.choice["hints"] and not editing:
        queued = f" ({len(lib.queue)})" if lib.queue else ""
        hint = (f"? help  / play  f search  o my files  a add  + save  d download  r prev  n next  u queue{queued}  p lists  i taste  "
                "space pause  m simple  , settings  q quit")
        if width(hint) > cols:
            hint = "? help  / play  f search  d download  u queue  m simple  , settings  q quit"
    draw_overlays(c, styles, lib, typing, prompt, hint, grey)

    frame, image = None, ""
    dim = int(styles.choice["brightness"][:-1])
    # kitty gets a real image; elsewhere each cell is two coloured pixels
    # a terminal cell is about twice as tall as it is wide
    size = (480, max(2, 480 * rows * 2 // cols // 2 * 2)) if picture else (cols, rows * 2)
    if video:
        mode = styles.choice["video"]
        frame = video.get(video_target(st, mode), st["pos"] if st and "pos" in st else 0, size, dim)
    look = preset if editing else styles.choice["background"]
    if not frame and covers and look in edit.PRESETS:
        url = (st or {}).get("art") or ""
        covers.fetch(url)
        data = EDIT_BACKDROP.frame(look, covers.images.get(url), url, size, dim, bands)
        frame = (data, *size) if data else None
    if not frame and covers and styles.choice["background"] == "album art":  # or video loading
        url = (st or {}).get("art") or ""
        covers.fetch(url)
        frame = (covers.backdrop(url, size, dim), *size)
    if not frame and covers and Image and styles.choice["background"] == "pictures":
        names, name = picture_names(), styles.choice["picture"]
        if names:
            if name not in names:  # per song: the same song always gets the same picture
                name = names[zlib.crc32((st or {}).get("title", "").encode()) % len(names)]
            data = covers.picture(name, size, dim)
            frame = (data, *size) if data else None
    if not frame and art and styles.choice["background"] == "generative":
        art.listen((st or {}).get("title", ""), bands, bool(st) and not st.get("paused", True))
        # kitty smooths a tiny image up to full size, which keeps this cheap
        small = (64, max(2, 64 * rows * 2 // cols // 2 * 2)) if picture else size
        frame = (art.frame(small, dim), *small)
        size = small
    if picture:
        image = picture.draw(frame, cols, rows)
    elif frame and frame[1:] == size:
        c.pixels = frame[0]
    sys.stdout.write("\x1b[?2026h\x1b[H" + image + round_art + "\x1b[H" + c.output() + "\x1b[?2026l")
    sys.stdout.flush()


EDIT_BACKDROP = edit.Backdrop()


def heard_song(mpv, st, pick):
    """What to record about the song mpv is playing."""
    if pick:
        return {"artist": pick["artist"], "title": pick["title"], "url": pick["url"],
                "source": "autoplay", "feats": pick["feats"], "why": pick["why"]}
    info = mpv.info or {}  # a preloaded song comes with proper artist and track names
    artist = (info.get("artists") or [None])[0] or info.get("artist")
    title = info.get("track")
    if not (artist and title):
        name = name_of(mpv.query)
        if "://" in name or os.path.exists(name) or " - " not in name:
            name = st.get("title") or name
        guess_artist, guess_title = recommend.split_name(name, st.get("uploader"))
        artist, title = artist or guess_artist, title or guess_title
    return {"artist": artist, "title": title, "url": st.get("url") or info.get("webpage_url") or "",
            "source": "you", "feats": None, "why": ""}


def main():
    style_error = load_user_styles()
    parser = argparse.ArgumentParser(prog="lahar", description="synced lyrics in the terminal")
    parser.add_argument("-t", "--text", choices=TEXT_STYLES, help="text style")
    parser.add_argument("-b", "--bars", choices=BAR_STYLES, help="bar style")
    parser.add_argument("--theme", choices=THEMES, help="colour theme")
    parser.add_argument("-s", "--simple", action="store_true", help="plain text, no visuals")
    parser.add_argument("-e", "--edit", choices=("off", *edit.PRESETS), help="edit preset")
    parser.add_argument("-p", "--playlist", help="play a saved playlist")
    parser.add_argument("--import", dest="import_file", metavar="FILE",
                        help="import a Spotify CSV or a text list, then exit")
    parser.add_argument("--add-picture", metavar="FILE", nargs="+",
                        help="add your own background images, then exit")
    parser.add_argument("song", nargs="*", help="song to search for and play")
    opts = parser.parse_args()
    if opts.add_picture:
        for path in opts.add_picture:
            try:
                print(f"added {add_picture(path)}")
            except Exception as e:
                sys.exit(f"lahar: can't add {path}: {e}")
        return
    if opts.import_file:
        try:
            name, n = import_playlist(opts.import_file)
        except (OSError, ValueError, csv.Error) as e:
            sys.exit(f"lahar: import failed: {e}")
        print(f"imported {n} songs into '{name}'")
        return
    if not sys.stdin.isatty():
        sys.exit("lahar: run me in a terminal")
    mpv, mpris = Mpv(), Mpris()
    cache, offset, typing, last_key = {}, 0.0, None, None
    prompt = "play"
    decoder = codecs.getincrementaldecoder("utf-8")("ignore")

    loader = Preloader()

    def play(q, back=False):
        saved = lib.downloads.saved(q)
        local = os.path.isfile(split_song(q)[0])
        if shutil.which("mpv") and (saved or local or shutil.which("yt-dlp")):
            if not back and mpv.query and mpv.query != q:
                lib.history = (lib.history + [mpv.query])[-50:]
            mpv.play(q, None if saved else loader.take(q), saved)
            return True
        return False

    def previous():
        if not lib.history:
            return lib.say("no previous song")
        current, last = mpv.query, lib.history.pop()
        taste.end("stop")  # going back is not a skip
        if not play(last, back=True):
            lib.history.append(last)
            return lib.say("playing needs mpv and yt-dlp")
        if current:
            lib.queue.insert(0, current)

    lib = Library(play)
    taste = recommend.Taste(HERE)
    auto, waiting = recommend.Autoplay(taste), False
    lib.taste, lib.autoplay = taste, auto
    if opts.playlist:
        try:
            lib.queue = load_playlist(opts.playlist)
        except (OSError, ValueError) as e:
            sys.exit(f"lahar: can't open playlist: {e}")
    own = []
    if opts.song and all(os.path.exists(a) for a in opts.song) \
            and any(os.path.isdir(a) or os.sep in a or a.lower().endswith(AUDIO) for a in opts.song):
        own = [song for a in opts.song for song in local_songs(a)]
        if not own:
            sys.exit("lahar: no music files found there")
        opts.song, lib.queue = [], own + lib.queue
    if opts.song or lib.queue:
        if not play(" ".join(opts.song) if opts.song else lib.queue.pop(0)):
            sys.exit("lahar: playing needs mpv and yt-dlp")

    # bring back last time's queue: n plays it now, or it follows the current song
    queue_file = os.path.join(HERE, "queue.json")
    if not opts.playlist and not own:
        kept = [q for q in load_json(queue_file, []) if isinstance(q, str)]
        if kept and kept[0] == mpv.query:  # asked for the song that was interrupted
            kept = kept[1:]
        lib.queue = kept
        if kept:
            lib.say(f"restored {len(kept)} queued songs, press n to play")
    saved_queue = None
    offsets_file = os.path.join(HERE, "offsets.json")
    offsets = load_json(offsets_file, {})

    def keep_queue():
        nonlocal saved_queue
        current = [mpv.query] if mpv.proc is not None else []
        songs = current + [q for q in lib.queue if q != lib.auto]
        if songs != saved_queue and save_json(queue_file, songs):
            saved_queue = songs

    def fetch(key, *args):
        cache[key] = remember_lyrics(song_key(key[1], key[2]), find_lyrics(*args))

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(0))
    spectrum, video, art = None, Video(), Generative()
    hype = Hype()
    kitty = os.environ.get("KITTY_WINDOW_ID") or "kitty" in os.environ.get("TERM", "")
    picture = Picture() if kitty and not os.environ.get("TMUX") else None  # tmux eats images
    cover_layer = Picture(7350, -1073741825, 32) if picture else None  # above the background
    try:
        tty.setcbreak(fd)
        query_theme(fd)
        spectrum = Spectrum()
        covers = Covers()
        styles = Styles(opts.text, opts.bars, style_error, opts.theme)
        if opts.simple:
            styles.choice["simple"] = True
        if opts.edit:
            styles.choice["edit"], styles.choice["simple"] = opts.edit, False
        sys.stdout.write("\x1b[?1049h\x1b[?25l")
        while True:
            mpv.tick()
            lib.tick()
            done = lib.downloads.tick()
            if done:
                lib.say(done)
            provider = styles.choice["lyrics"]
            if mpv.proc is not None and not mpv.alive():  # song ended, not stopped by us
                if not mpv.found:  # found is set while it is still searching
                    taste.end("failed" if mpv.proc.returncode else "ended")
                if mpv.proc.returncode:
                    lib.say(f"couldn't play: {name_of(mpv.query)}")
                mpv.proc = None
                waiting = True
                if lib.queue:
                    lib.next()
                elif not styles.choice["autoplay"]:
                    waiting = False
                    lib.say("queue finished. Autoplay is off, turn it on with ,")
            if mpv.alive():
                waiting = False
            if mpv.alive():
                st = mpv.state()
            elif waiting and styles.choice["autoplay"]:
                # stay here, don't jump to the browser while picking the next song
                st = {"loading": True, "title": "finding the next song"}
            else:
                st = mpris.state()
            if taste.active and taste.active["serial"] != mpv.serial:
                taste.end("next")  # something else was started over it
            if mpv.alive() and st and not st.get("loading"):
                song = heard_song(mpv, st, auto.picks.get(mpv.query))
                taste.listening(mpv.serial, song, st.get("pos"), st.get("dur"))
                auto.why = song["why"]
            if taste.problem:
                lib.say(taste.problem)
                taste.problem = ""
            if video.problem:
                lib.say(video.problem)
                video.problem = ""
            if not styles.choice["autoplay"]:
                lib.drop_auto()
                auto.take()
            elif ((mpv.alive() and not st.get("loading")) or waiting) and not lib.queue:
                auto.want()
                if auto.problem:
                    waiting = False
                    lib.say(auto.problem)
                    auto.problem = ""
                found = auto.take()
                if found:
                    lib.say(f"autoplay queued: {name_of(found['line'])} ({found['why']})")
                    lib.queue.append(found["line"])
                    lib.auto = found["line"]
                    if waiting:  # the last song ended before we had one
                        waiting = False
                        lib.next()
            keep_queue()
            # once this song is going, get the next one ready
            if not styles.choice["preload"]:
                loader.close()
            elif not (mpv.alive() and st.get("loading")):
                loader.want(lib.queue[0] if lib.queue and not lib.downloads.saved(lib.queue[0]) else None)
            upcoming = loader.ready()
            if upcoming:  # its lyrics and cover can be fetched early too
                title = upcoming.get("title") or name_of(loader.query)
                if (provider, "", title) not in cache:
                    cache[provider, "", title] = None
                    threading.Thread(target=fetch, daemon=True, args=(
                        (provider, "", title), "", title, upcoming.get("duration") or 0, loader.query,
                        "", upcoming, provider)).start()
                covers.fetch(youtube_thumb(upcoming.get("webpage_url")))
            lyr = None
            if st and not st.get("loading"):
                key = (provider, st["artist"], st["title"])
                if key != last_key:
                    last_key, offset = key, offsets.get(song_key(*key[1:]), 0.0)
                if key not in cache and (styles.choice["simple"] or styles.choice["view"] == "lyrics"
                                     or styles.choice["edit"] != "off"):
                    cache[key] = None
                    artist = st["artist"]
                    threading.Thread(target=fetch, daemon=True, args=(
                        key, artist, st["title"], st["dur"], st["query"], st.get("url", ""),
                        None, provider)).start()
                lyr = cache.get(key)
            # for mpv, keep the words that found the song, so it plays the same again
            lib.current = ""
            if st and st.get("source", "mpv") == "mpv":
                lib.current = mpv.query
                bare = lib.current == split_song(lib.current)[0] and "://" in lib.current
                if bare and not st.get("loading"):
                    lib.current = clean(st["title"])
            elif st:
                lib.current = " - ".join(filter(None, (st["artist"], clean(st["title"]))))
            playing = bool(st) and not st.get("paused", True)
            if styles.choice["simple"]:
                video.close()  # stop ffmpeg and take down any pictures
                if picture:
                    sys.stdout.write(picture.clear() + cover_layer.clear())
                render_simple(st, lyr, offset, typing, styles, lib, prompt)
            else:
                covers.update(st.get("art") if st else "", (THEMES.get(styles.choice["theme"]) or [None])[0])
                bands = spectrum.bands(playing)
                heard = spectrum.raw if spectrum.proc and spectrum.proc.poll() is None else None
                strength = hype.update(st, heard) if styles.choice["dj"] else 0
                render(st, lyr, offset, typing, bands, styles, lib, prompt,
                       video, picture, covers, art, cover_layer, strength)

            if not select.select([fd], [], [], 0.03)[0]:
                continue
            data = decoder.decode(os.read(fd, 1024))
            if typing is not None:
                if data == "\x1b":
                    typing = None
                    continue
                if data.startswith("\x1b"):
                    continue
                for ch in data:
                    if ch in "\r\n":
                        lib.submit(prompt, typing.strip(), mpv.alive())
                        typing = None
                        break
                    if ch in "\x7f\b":
                        typing = typing[:-1]
                    elif ch.isprintable():
                        typing += ch
            elif styles.row is not None:
                for k in re.findall(r"\x1b\[[A-D]|.", data, re.S):
                    if styles.row is None:
                        break
                    styles.key(k)
            elif lib.view:
                for k in re.findall(r"\x1b\[[A-D]|.", data, re.S):
                    if not lib.view or typing is not None:
                        break
                    wanted = lib.key(k, mpv.alive())
                    if wanted:
                        prompt, typing = wanted, ""
            elif data == ",":
                styles.row = 0
            elif data == "q":
                break
            elif data == "S":
                lib.credit_until = time.monotonic() + 3
            elif data in ("/", "a"):
                prompt, typing = "play" if data == "/" else "add", ""
            elif data == "f":
                prompt, typing = "search", ""
            elif data == "o":
                prompt, typing = "file or folder", ""
            elif data == "n":
                lib.next()
            elif data == "r":
                previous()
            elif data == "?":
                lib.open("help")
            elif data in ("9", "0"):
                step = 5 if data == "0" else -5
                if mpv.alive():
                    lib.say(f"volume {mpv.change_volume(step)}%")
                elif st and not st.get("loading"):
                    subprocess.run(["playerctl", "-p", st["source"], "volume",
                                    f"0.05{'+' if step > 0 else '-'}"], capture_output=True)
            elif data == "d":
                # the exact upload if we know it, otherwise search by name
                song = (st or {}).get("url") or lib.current
                if st and st.get("url") and lib.current:
                    song = f"{clean(st['title'])} <{st['url']}>"
                if not song or (st or {}).get("loading"):
                    lib.say("nothing to download yet")
                else:
                    wanted = lib.download(song, lib.current)
                    if wanted:
                        prompt, typing = wanted, ""
            elif data == "+":
                lib.pick(lib.current)
            elif data == "i":
                lib.tab = 0
                lib.open("taste")
            elif data in ("u", "p"):
                lib.open("queue" if data == "u" else "lists")
            elif data == "t":
                styles.cycle("text")
            elif data == "e":
                if styles.choice["simple"]:
                    styles.cycle("simple")  # simple mode would hide the edit
                    styles.choice["edit"] = "off"
                styles.cycle("edit")
                lib.say(f"edit: {styles.choice['edit']}  (e for next)")
            elif data == "m":
                styles.cycle("simple")
            elif data == "v":
                styles.cycle("view")
            elif data == "b":
                styles.cycle("bars", BAR_STYLES)
            elif data == "s":
                taste.end("stop")
                waiting = False
                mpv.stop()
            elif data in "[]":
                offset += 0.25 if data == "]" else -0.25
                if last_key:
                    offsets[song_key(*last_key[1:])] = offset
                    save_json(offsets_file, offsets)
            elif data == " ":
                if mpv.alive():
                    mpv.cmd("cycle", "pause")
                elif st:
                    subprocess.run(["playerctl", "-p", st["source"], "play-pause"],
                                   capture_output=True)
                    mpris.stamp = 0
            elif data in ("\x1b[C", "\x1b[D"):
                step = 5 if data == "\x1b[C" else -5
                if mpv.alive():
                    mpv.cmd("seek", step)
                elif st:
                    subprocess.run(["playerctl", "-p", st["source"], "position",
                                    f"{abs(step)}{'+' if step > 0 else '-'}"],
                                   capture_output=True)
                    mpris.stamp = 0
    except KeyboardInterrupt:
        pass
    finally:
        keep_queue()
        taste.end("quit")
        video.close()
        if picture:
            sys.stdout.write(picture.clear() + cover_layer.clear())
        loader.close()
        lib.stop_search()
        lib.downloads.close()
        mpv.stop()
        if spectrum:
            spectrum.close()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        sys.stdout.write("\x1b[?25h\x1b[?1049l")


if __name__ == "__main__":
    main()
