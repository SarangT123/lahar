"""lahar's own recommender: it learns what you like, on your computer only.

Every song lahar plays goes into taste.db (SQLite). Candidates come from
YouTube Mix through yt-dlp; a small model, trained on what you finished and
skipped, chooses between them. Standard library only.
"""
import json
import math
import os
import random
import re
import sqlite3
import subprocess
import threading
import time

HALF_LIFE = 30 * 86400  # a play counts half as much after a month
ENOUGH = 20             # plays before it says anything about your taste
MIX_SIZE = 25
EXPLORE = 0.1           # how often it takes a chance on a lower ranked song

# the model's starting opinion; your autoplay history moves these
PRIOR = {"bias": 0.3, "artist": 1.5, "hour": 0.4, "votes": 1.0, "rank": 0.6,
         "new": -0.1, "known": 0.2}
WHY = {"artist": "you usually finish this artist", "hour": "it suits this time of day",
       "votes": "close to several recent songs", "rank": "close to a recent song",
       "new": "an artist that's new to you", "known": "you finished it before"}
VERSIONS = ("live", "remix", "cover", "karaoke", "instrumental", "sped up", "slowed",
            "reverb", "nightcore", "8d", "reaction", "1 hour", "loop", "jukebox")


# ---- names -----------------------------------------------------------------
def artist_key(artist):
    a = re.sub(r"\s*-\s*topic$|vevo$|\s+official$", "", (artist or "").strip(), flags=re.I)
    a = re.split(r"\s*(?:,|&|\s(?:x|feat\.?|ft\.?)\s)\s*", a, maxsplit=1, flags=re.I)[0]
    return " ".join(a.lower().split())


def title_key(title):
    t = re.sub(r"[(\[].*?[)\]]", " ", (title or "").lower())
    t = re.split(r"\s[|｜]\s", t.strip())[0]
    return " ".join(t.split())


def split_name(name, channel=""):
    """'Artist - Title' -> (artist, title); otherwise the channel is the artist."""
    name = re.sub(r"[(\[][^)\]]*(official|video|audio|lyric|visuali[sz]er)[^)\]]*[)\]]",
                  "", name or "", flags=re.I).strip()
    if " - " in name:
        artist, title = name.split(" - ", 1)
    else:
        artist, title = re.sub(r"\s*-\s*Topic$|VEVO$", "", channel or ""), name
    return artist.strip(), title.strip()


def video_id(url):
    m = re.search(r"(?:[?&]v=|youtu\.be/|/shorts/)([\w-]{11})", url or "")
    return m[1] if m else None


def bucket(ts):
    hour = time.localtime(ts).tm_hour
    return "night" if hour < 5 or hour >= 22 else \
        "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"


def age_weight(ts, now):
    return 0.5 ** (max(0, now - ts) / HALF_LIFE)


# ---- the model -------------------------------------------------------------
def chance(weights, feats):
    z = sum(weights[k] * feats.get(k, 0) for k in weights)
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


def train(plays, now):
    """Logistic regression over autoplay's picks, pulled towards PRIOR.
    Recomputed from the log each time, so forgetting a song really forgets it."""
    weights = dict(PRIOR)
    data = [(p["feats"], 1.0 if p["outcome"] == "finished" else 0.0, age_weight(p["ts"], now))
            for p in plays if p["feats"] and p["outcome"] in ("finished", "skipped")][-500:]
    for _ in range(8 if data else 0):
        for feats, liked, w in data:
            error = (liked - chance(weights, feats)) * w
            for k in weights:
                pull = 0.01 * (PRIOR[k] - weights[k])
                weights[k] += 0.05 * error * feats.get(k, 0) + pull
    return weights


def artist_stats(plays, now):
    """artist key -> faded counts of finished and skipped, plus the raw counts."""
    stats = {}
    for p in plays:
        if not p["akey"]:
            continue
        s = stats.setdefault(p["akey"], {"name": p["artist"], "good": 0.0, "bad": 0.0,
                                         "plays": 0, "skips": 0, "hours": {}})
        s["name"] = p["artist"]
        s["plays"] += 1
        s["skips"] += p["outcome"] == "skipped"
        if p["outcome"] in ("finished", "skipped"):
            field = "good" if p["outcome"] == "finished" else "bad"
            w = age_weight(p["ts"], now)
            s[field] += w
            h = s["hours"].setdefault(bucket(p["ts"]), {"good": 0.0, "bad": 0.0})
            h[field] += w
    return stats


def liking(counts):
    """-1 (always skipped) to 1 (always finished); 0 when unknown."""
    if not counts:
        return 0.0
    return 2 * (counts["good"] + 1) / (counts["good"] + counts["bad"] + 2) - 1


def features(song, stats, known, now):
    s = stats.get(song["akey"])
    return {"bias": 1.0, "artist": liking(s),
            "hour": liking(s["hours"].get(bucket(now))) if s else 0.0,
            "votes": song.get("votes", 0.0), "rank": song.get("rank", 0.0),
            "new": 0.0 if s else 1.0, "known": 1.0 if song["skey"] in known else 0.0}


def reason(weights, feats, mark):
    if mark > 0:
        return "you asked for more of this artist"
    helps = sorted(((weights[k] * feats[k], k) for k in WHY), reverse=True)
    words = [WHY[k] for value, k in helps if value > 0.15][:2]
    return ", ".join(words) or "something to try"


# ---- candidates ------------------------------------------------------------
def ytdlp(target, limit):
    out = subprocess.run(
        ["yt-dlp", "--quiet", "--no-warnings", "--flat-playlist", "--yes-playlist",
         "--playlist-end", str(limit),
         "-J", "--", target], capture_output=True, text=True, timeout=45)
    if out.returncode:
        raise OSError((out.stderr.strip().splitlines() or ["yt-dlp failed"])[-1])
    return [e for e in json.loads(out.stdout).get("entries") or [] if e and e.get("id")]


def fetch_mix(seed, cache, run=ytdlp):
    vid = video_id(seed["url"])
    if not vid:  # played without an address: find it by name
        hits = run(f"ytsearch1:{seed['artist']} {seed['title']}".strip(), 1)
        if not hits:
            return []
        vid = hits[0]["id"]
    if vid not in cache:
        cache[vid] = run(f"https://www.youtube.com/watch?v={vid}&list=RD{vid}", MIX_SIZE)
    return cache[vid]


def gather(seeds, mixes):
    """Merge the Mixes: a song in more of them, or higher up, scores better."""
    songs = {}
    for mix in mixes:
        for rank, e in enumerate(mix):
            artist, title = split_name(e.get("title"), e.get("channel") or e.get("uploader"))
            akey, tkey = artist_key(artist), title_key(title)
            if not tkey:
                continue
            song = songs.setdefault(f"{akey}|{tkey}", {
                "artist": artist, "title": title, "akey": akey, "skey": f"{akey}|{tkey}",
                "vid": e["id"], "raw": e.get("title") or "", "duration": e.get("duration") or 0,
                "votes": 0.0, "rank": 0.0})
            song["votes"] += 1 / max(1, len(mixes))
            song["rank"] = max(song["rank"], 1 - rank / MIX_SIZE)
    return list(songs.values())


def rejected(song, snap):
    """Why this candidate can't be used, or "" if it can."""
    if song["skey"] in snap["recent"] or song["vid"] in snap["recent_ids"]:
        return "heard recently"
    if song["duration"] and not 60 <= song["duration"] <= 600:
        return "too short or too long"
    title, asked = song["raw"].lower(), " ".join(snap["asked"])
    if any(re.search(rf"\b{v}\b", title) and not re.search(rf"\b{v}\b", asked)
           for v in VERSIONS):
        return "live, remix or other version"
    return ""


def playable(song, snap):
    return not rejected(song, snap)


def choose(songs, snap, rng=random):
    """Score the candidates and pick one, mostly from the best."""
    pool = [s for s in songs if playable(s, snap)]
    spaced = [s for s in pool if s["akey"] not in snap["last_artists"]]
    pool = spaced or pool
    if not pool:
        return None
    scored = []
    for s in pool:
        feats = features(s, snap["stats"], snap["known"], snap["now"])
        mark = snap["marks"].get(s["akey"], 0)
        z = sum(snap["weights"][k] * feats[k] for k in feats) + 2 * mark
        scored.append((z, rng.random(), s, feats, mark))
    scored.sort(key=lambda x: x[:2], reverse=True)
    if rng.random() < EXPLORE and len(scored) > 8:
        z, _, s, feats, mark = rng.choice(scored[8:])
        why = "trying something a bit different"
    else:
        top = scored[:8]
        weights = [math.exp((x[0] - top[0][0]) / 0.5) for x in top]
        z, _, s, feats, mark = rng.choices(top, weights)[0]
        why = reason(snap["weights"], feats, mark)
    sec = int(s["duration"])
    length = f" [{sec // 60}:{sec % 60:02d}]" if sec else ""
    name = f"{s['artist']} - {s['title']}" if s["artist"] else s["title"]
    url = f"https://www.youtube.com/watch?v={s['vid']}"
    name = " ".join(name.replace("<", "(").replace(">", ")").split())
    return {"line": f"{name}{length} <{url}>", "artist": s["artist"], "title": s["title"],
            "url": url, "feats": feats, "why": why}


def recommend(snap, cache, rng=random, run=ytdlp):
    """(pick or None, problem). Needs no database, so it can run in a thread."""
    mixes, problem = [], ""
    for seed in snap["seeds"]:
        try:
            mixes.append(fetch_mix(seed, cache, run))
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            problem = str(e)
    songs = gather(snap["seeds"], mixes)
    pick = choose(songs, snap, rng)
    if not pick:  # no usable Mix: search for more by the same artists
        found = []
        for seed in snap["seeds"]:
            query = seed["artist"] or seed["title"]
            try:
                found.append(run(f"ytsearch15:{query} songs", 15))
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                problem = str(e)
        pick = choose(gather(snap["seeds"], found), snap, rng)
        if pick:
            pick["why"] = "found by searching (the Mix had nothing new)"
    if not pick:  # fall back to songs you have finished before
        relaxed = dict(snap, recent=snap["spent"], recent_ids=set())
        pick = choose(snap["familiar"], relaxed, rng)
        if pick:
            pick["why"] = "a song you finished before (no new ones found)"
    if pick:
        return pick, ""
    if not snap["seeds"]:
        why = "play a song first"
    elif problem:
        why = problem
    elif not songs:
        why = "YouTube returned an empty Mix"
    else:
        why = f"all {len(songs)} songs in the Mix were filtered out"
    return None, f"autoplay found no new song: {why}"


# ---- the log ---------------------------------------------------------------
class Taste:
    """The database. Use it from one thread only."""

    def __init__(self, folder):
        self.folder, self.problem = folder, ""
        self.path = os.path.join(folder, "taste.db")
        try:
            self.db = self.open(self.path)
        except sqlite3.Error as e:
            self.problem = f"can't open taste.db, not saving: {e}"
            self.db = self.open(":memory:")
        self.active = None  # the song being listened to

    @staticmethod
    def open(path):
        db = sqlite3.connect(path, timeout=2)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA secure_delete = ON")  # forgotten means gone from the file
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS plays (id INTEGER PRIMARY KEY, ts REAL,"
                       " artist TEXT, akey TEXT, title TEXT, skey TEXT, url TEXT, source TEXT,"
                       " pos REAL, dur REAL, outcome TEXT, feats TEXT, why TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS marks (akey TEXT PRIMARY KEY, mark INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        return db

    def write(self, sql, args=()):
        try:
            with self.db:
                self.db.execute(sql, args)
        except sqlite3.Error as e:
            self.problem = f"couldn't save to taste.db: {e}"

    def plays(self):
        try:
            rows = self.db.execute("SELECT * FROM plays ORDER BY ts, id").fetchall()
        except sqlite3.Error as e:
            self.problem = f"couldn't read taste.db: {e}"
            return []
        out = []
        for row in rows:
            p = dict(row)
            try:
                p["feats"] = json.loads(p["feats"]) if p["feats"] else None
            except ValueError:
                p["feats"] = None
            out.append(p)
        return out

    def marks(self):
        try:
            return {r["akey"]: r["mark"] for r in self.db.execute("SELECT * FROM marks")}
        except sqlite3.Error:
            return {}

    @property
    def paused(self):
        try:
            row = self.db.execute("SELECT value FROM settings WHERE key = 'paused'").fetchone()
        except sqlite3.Error:
            return False
        return bool(row) and row["value"] == "1"

    def toggle_pause(self):
        self.write("INSERT OR REPLACE INTO settings VALUES ('paused', ?)",
                   ("0" if self.paused else "1",))

    # -- listening --
    def listening(self, serial, song, pos, dur):
        """Call while a song plays. song: artist, title, url, source, feats, why."""
        if not self.active or self.active["serial"] != serial:
            self.active = dict(song, serial=serial, pos=0, dur=0, ts=time.time())
        a = self.active
        a["pos"], a["dur"] = pos or a["pos"], dur or a["dur"]
        a["url"] = song.get("url") or a["url"]

    def end(self, how):
        """how: 'ended', 'next', 'stop', 'quit' or 'failed'."""
        a, self.active = self.active, None
        if not a or a.get("forgotten") or how == "failed" or self.paused:
            return
        done = a["pos"] / a["dur"] if a["dur"] else 0
        if how == "ended" or done >= 0.8:
            outcome = "finished"
        elif how == "next" and a["pos"] < 30 and a["dur"] > 60:
            outcome = "skipped"
        elif a["pos"] < 5:
            return
        else:
            outcome = "partial"  # says little either way
        akey = artist_key(a["artist"])
        self.write("INSERT INTO plays (ts, artist, akey, title, skey, url, source, pos, dur,"
                   " outcome, feats, why) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (a["ts"], a["artist"], akey, a["title"], f"{akey}|{title_key(a['title'])}",
                    a["url"], a["source"], a["pos"], a["dur"], outcome,
                    json.dumps(a["feats"]) if a.get("feats") else None, a.get("why", "")))

    # -- choosing --
    def snapshot(self, tried=()):
        """Everything recommend() needs, read now so it can run elsewhere."""
        plays, now = self.plays(), time.time()
        current = []
        if self.active:
            a = self.active
            akey = artist_key(a["artist"])
            current = [] if a.get("forgotten") else [dict(a, akey=akey, skey=f"{akey}|{title_key(a['title'])}",
                            outcome="playing")]
        everything = plays + current
        recent = everything[-200:] + [p for p in everything if now - p["ts"] < 14 * 86400]
        # seeds: the current song, then recent ones you liked, your own picks first
        liked = [p for p in plays[-30:] if p["outcome"] != "skipped"][::-1]
        liked.sort(key=lambda p: p["source"] != "you")
        seeds, seen = [], set()
        for p in current + liked:
            if p["skey"] not in seen and len(seeds) < 3:
                seeds.append({k: p[k] for k in ("artist", "title", "url")})
                seen.add(p["skey"])
        finished = {p["skey"]: p for p in plays if p["outcome"] == "finished"}
        last30 = {p["skey"] for p in everything[-30:]}
        familiar = [{"artist": p["artist"], "title": p["title"], "akey": p["akey"],
                     "skey": p["skey"], "vid": video_id(p["url"]), "raw": p["title"],
                     "duration": p["dur"]} for p in finished.values()
                    if video_id(p["url"]) and p["skey"] not in last30]
        lately = {p["skey"] for p in recent} | set(tried)
        return {"now": now, "seeds": seeds, "marks": self.marks(),
                "stats": artist_stats(plays, now), "weights": train(plays, now),
                "known": set(finished), "recent": lately,
                "recent_ids": {video_id(p["url"]) for p in recent} - {None},
                "last_artists": {p["akey"] for p in everything[-3:]} - {""},
                "asked": [p["title"].lower() for p in everything[-10:] if p["source"] == "you"],
                # the fallback may repeat older songs, only not very recent ones
                "familiar": familiar, "spent": last30 | set(tried)}

    # -- what you can see and change --
    def overview(self):
        """(label, value) rows describing what it has worked out."""
        plays = self.plays()
        rows = [("learning", "paused" if self.paused else "on"), ("plays recorded", str(len(plays)))]
        if len(plays) < ENOUGH:
            rows.append(("still learning", f"{ENOUGH - len(plays)} more plays"))
            return rows
        seen, songs, new, new_done, repeats = set(), set(), 0, 0, 0
        for p in plays:
            if p["akey"] and p["akey"] not in seen:
                seen.add(p["akey"])
                if p["outcome"] in ("finished", "skipped"):
                    new += 1
                    new_done += p["outcome"] == "finished"
            repeats += p["skey"] in songs
            songs.add(p["skey"])
        if new >= 5:
            share = new_done / new
            kind = "explorer" if share >= 0.6 else "loyalist" if share < 0.4 else "in between"
            rows.append((kind, f"finished {new_done} of {new} new"))
        skips = sorted(p["pos"] for p in plays if p["outcome"] == "skipped")
        share = len(skips) / len(plays)
        kind = "patient" if share < 0.15 else "picky" if share > 0.35 else "fairly patient"
        rows.append((kind, f"skip {round(100 * share)}% of songs"))
        if skips:
            rows.append(("you usually skip after", f"{round(skips[len(skips) // 2])} s"))
        rows.append(("replays", f"{round(100 * repeats / len(plays))}% of plays"))
        times = [bucket(p["ts"]) for p in plays]
        rows.append(("you listen most", "at night" if max(set(times), key=times.count) == "night"
                     else f"in the {max(set(times), key=times.count)}"))
        return rows

    def model_rows(self):
        weights = train(self.plays(), time.time())
        names = {"artist": "artist you finish", "hour": "fits the time", "votes": "in several mixes",
                 "rank": "high in a mix", "new": "new artist", "known": "finished before"}
        return [(f"weight: {names[k]}", f"{weights[k]:+.2f}") for k in names]

    def artists(self):
        """(key, name, description), liked first."""
        stats, marks = artist_stats(self.plays(), time.time()), self.marks()
        order = sorted(stats, key=lambda k: (marks.get(k, 0), liking(stats[k]), stats[k]["plays"]),
                       reverse=True)
        out = []
        for k in order:
            s, mark = stats[k], marks.get(k, 0)
            tag = "more · " if mark > 0 else "less · " if mark < 0 else ""
            out.append((k, s["name"], f"{tag}{s['plays']} played, {s['skips']} skipped"))
        return out

    def history(self):
        """(song key, name, outcome), newest first."""
        return [(p["skey"], f"{p['artist']} - {p['title']}" if p["artist"] else p["title"],
                 p["outcome"]) for p in self.plays()[::-1]]

    def set_mark(self, akey, mark):
        if self.marks().get(akey) == mark:  # press again to undo
            self.write("DELETE FROM marks WHERE akey = ?", (akey,))
        else:
            self.write("INSERT OR REPLACE INTO marks VALUES (?, ?)", (akey, mark))

    def forget_artist(self, akey):
        self.write("DELETE FROM plays WHERE akey = ?", (akey,))
        self.write("DELETE FROM marks WHERE akey = ?", (akey,))
        if self.active and artist_key(self.active["artist"]) == akey:
            self.active["forgotten"] = True  # don't record it again when it ends

    def forget_song(self, skey):
        self.write("DELETE FROM plays WHERE skey = ?", (skey,))
        a = self.active
        if a and f"{artist_key(a['artist'])}|{title_key(a['title'])}" == skey:
            a["forgotten"] = True

    def reset(self):
        self.write("DELETE FROM plays")
        self.write("DELETE FROM marks")
        if self.active:
            self.active["forgotten"] = True

    def export(self):
        path = os.path.join(self.folder, "taste-export.json")
        data = {"plays": self.plays(), "marks": self.marks(),
                "weights": train(self.plays(), time.time())}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
        return path


# ---- autoplay --------------------------------------------------------------
class Autoplay:
    def __init__(self, taste):
        self.taste = taste
        self.found, self.busy, self.after = None, False, 0
        self.problem = ""
        self.picks, self.tried, self.cache = {}, set(), {}
        self.why = ""  # why the current autoplay song was chosen

    def want(self):
        """Look for the next song in the background."""
        if self.busy or self.found or time.monotonic() < self.after:
            return
        self.busy = True
        snap = self.taste.snapshot(self.tried)

        def work():
            try:
                self.found, self.problem = recommend(snap, self.cache)
            except Exception as e:
                self.problem = f"autoplay failed: {e}"
            if not self.found:
                self.after = time.monotonic() + 30  # don't hammer a failing service
            self.busy = False
        threading.Thread(target=work, daemon=True).start()

    def take(self):
        found, self.found = self.found, None
        if found:
            self.picks[found["line"]] = found
            self.tried.add(f"{artist_key(found['artist'])}|{title_key(found['title'])}")
        return found


def diagnose(folder):
    """python3 recommend.py: shows what autoplay gets from YouTube."""
    snap, cache = Taste(folder).snapshot(), {}
    if not snap["seeds"]:
        return print("Nothing to start from: play a song in lahar for a while first.")
    for seed in snap["seeds"]:
        print(f"\nseed: {seed['artist']} - {seed['title']}\n  address: {seed['url'] or '(none)'}")
        try:
            songs = gather([seed], [fetch_mix(seed, cache)])
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            print(f"  error: {e}")
            continue
        print(f"  songs in Mix: {len(songs)}")
        for song in songs:
            print(f"    {rejected(song, snap) or 'usable':30} {song['raw']}")


if __name__ == "__main__":
    diagnose(os.path.dirname(os.path.realpath(__file__)))
