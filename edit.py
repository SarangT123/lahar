"""Edit presets: a lyric style, an effect and a background made to go together.

Each part is also an ordinary choice in settings, so it can be used by itself.
To add a preset, write the three parts and add a line to PRESETS.
Lyrics only carry a time per line, so word timing is estimated from word length.
Nothing flashes the whole screen.
"""
import functools, math, subprocess, time, unicodedata, zlib

try:
    from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ImageStat
except ImportError:  # plain words and no picture
    Image = None

# name -> the colours its background is graded with (shadow, middle, light),
# how strong the grade is, and how much it moves with the bass
PRESETS = {
    "mass": {"tones": ((90, 0, 0), (255, 110, 0), (255, 225, 140)), "tint": 0.75, "punch": 0.14, "blur": 1, "lift": 0.0},
    "phonk": {"tones": ((45, 0, 90), (200, 0, 90), (230, 200, 255)), "tint": 0.9, "punch": 0.12, "blur": 0, "lift": -0.1},
    "feel good": {"tones": ((0, 110, 140), (255, 170, 70), (255, 245, 200)), "tint": 0.3, "punch": 0.04, "blur": 2, "lift": 0.15},
    "romance": {"tones": ((110, 20, 80), (235, 105, 150), (255, 225, 230)), "tint": 0.6, "punch": 0.0, "blur": 5, "lift": 0.05},
}


def bass(bands):
    return min(1.0, sum(bands[:6]) / 6 * 1.4)


def ease(t):
    """0 to 1, fast at first."""
    return 1 - (1 - max(0.0, min(1.0, t))) ** 3


def schedule(words, frac, age):
    """(index of the word on screen, seconds since it appeared)."""
    weights = [len(w) + 2 for w in words]
    total, before, index, start = sum(weights), 0, 0, 0.0
    for i, weight in enumerate(weights):
        if before / total <= frac:
            index, start = i, before / total
        before += weight
    if frac >= 1:  # the line has been sung: the last word stays
        return index, 1.0
    span = age / frac if frac > 0.01 else 0
    return index, max(0.0, age - start * span) if span else age


# ---- background ---------------------------------------------------------
@functools.lru_cache(maxsize=4)
def vignette(size):
    mask = Image.new("L", (64, 36))
    px = mask.load()
    for y in range(36):
        for x in range(64):
            r = math.hypot((x - 31.5) / 32, (y - 17.5) / 18)
            px[x, y] = int(255 * max(0.25, min(1.0, 1.35 - r * 0.8)))
    return mask.resize(size, Image.BILINEAR).convert("RGB")


@functools.lru_cache(maxsize=4)
def gradient(colours, size):
    """A stand-in for songs without cover art."""
    img = Image.new("RGB", (3, 1))
    img.putdata(list(colours))
    return img.resize((256, 144), Image.BICUBIC)


def grade(img, look):
    """Tint the picture towards the preset's colours and let the lights glow."""
    img = img.convert("RGB").resize((480, max(2, 480 * img.height // img.width)), Image.BICUBIC)
    if look["blur"]:
        img = img.filter(ImageFilter.GaussianBlur(look["blur"]))
    grey = ImageOps.autocontrast(img.convert("L"), cutoff=1)
    low, mid, high = look["tones"]
    tinted = ImageOps.colorize(grey, black=tuple(v // 9 for v in low),
                               mid=tuple(v * 3 // 5 for v in mid), white=high)
    img = Image.blend(ImageEnhance.Color(img).enhance(1.4), tinted, look["tint"])
    lights = img.point(lambda v: max(0, v - 120) * 2).filter(ImageFilter.GaussianBlur(14))
    return ImageChops.screen(img, lights)


@functools.lru_cache(maxsize=8)
def glow(colour):
    """A soft round patch of light."""
    mask = Image.radial_gradient("L").point(lambda v: max(0, 255 - v * 2))
    return Image.composite(Image.new("RGB", mask.size, colour), Image.new("RGB", mask.size), mask)


def leaks(size, colours, now, power):
    """Two patches of coloured light drifting across the frame."""
    w, h = 96, 54
    layer = Image.new("RGB", (w, h))
    for n, colour in enumerate((colours[0], colours[2])):
        d = int(w * (0.8 + 0.25 * power))
        patch = Image.new("RGB", (w, h))
        x = int(w * (n + 0.18 * math.sin(now * 0.31 + n * 2))) - d // 2
        y = int(h * (n + 0.3 * math.sin(now * 0.23 + n))) - d // 2
        # quantised so theme colours fading between songs reuse the patch
        patch.paste(glow(tuple(v // 16 * 16 for v in colour)).resize((d, d)), (x, y))
        layer = ImageChops.screen(layer, patch)
    layer = ImageEnhance.Brightness(layer).enhance(0.3 + 0.3 * power)
    return layer.resize(size, Image.BILINEAR)


ROLL_OFF = [v if v < 110 else 110 + (v - 110) * 2 // 5 for v in range(256)]


class Backdrop:
    """The cover, slowly zooming and punching in on the bass, as RGB bytes."""

    def __init__(self):
        self.key, self.data, self.prepared = None, None, (None, None, 1.0)

    def frame(self, name, cover, url, size, dim, bands):
        if not Image:
            return None
        look, now = PRESETS[name], time.monotonic()
        key = (name, url if cover else "", size, dim, int(now * 10))  # 10 a second is plenty
        if key == self.key:
            return self.data
        source = (name, url if cover else "")
        if self.prepared[0] != source:
            img = grade(cover or gradient(look["tones"], size), look)
            light = max(1, ImageStat.Stat(img.convert("L")).mean[0])
            self.prepared = source, img, min(1.2, 100 / light)  # tame pale covers
        _, img, expose = self.prepared
        w, h = size
        power = bass(bands)
        zoom = 1.12 + 0.08 * math.sin(now * 0.21) + look["punch"] * power
        cw = img.width / zoom
        ch = min(img.height / zoom, cw * h / w)
        cw = ch * w / h
        x = (img.width - cw) * (0.5 + 0.45 * math.sin(now * 0.13))
        y = (img.height - ch) * (0.5 + 0.45 * math.sin(now * 0.17))
        shot = img.resize((w, h), Image.BILINEAR, box=(x, y, x + cw, y + ch))
        level = expose * (0.45 + dim / 100 + look["lift"] + look["punch"] * power)
        shot = ImageEnhance.Brightness(shot).enhance(level)
        shot = ImageChops.screen(shot, leaks(size, look["tones"], now, power * look["punch"] * 8))
        shot = ImageChops.multiply(shot, vignette(size))
        # roll off the brightest parts, or white lettering vanishes into them
        shot = shot.point(ROLL_OFF * 3)
        if name == "phonk" and h >= 200:  # scan lines, only on a real picture
            lines = Image.new("L", (1, 4), 255)
            lines.putpixel((0, 3), 120)
            strip = Image.new("L", (1, h))
            for top in range(0, h, 4):
                strip.paste(lines, (0, top))
            shot = ImageChops.multiply(shot, strip.resize((w, h), Image.NEAREST).convert("RGB"))
        self.key, self.data = key, shot.tobytes()
        return self.data


# ---- lettering ----------------------------------------------------------
@functools.lru_cache(maxsize=256)
def lettering(word, face, max_w, max_h, angle=0):
    """The word as large as fits, as (dots, width, height)."""
    font = ImageFont.truetype(face, 100)
    left, top, right, bottom = font.getbbox(word)
    scale = min(max_w / max(1, right - left), max_h / max(1, bottom - top))
    font = ImageFont.truetype(face, max(8, int(100 * scale)))
    left, top, right, bottom = font.getbbox(word)
    img = Image.new("L", (max(1, int(right - left) + 2), max(1, int(bottom - top) + 2)))
    ImageDraw.Draw(img).text((1 - left, 1 - top), word, 255, font=font)
    if angle:
        img = img.rotate(angle, Image.BICUBIC, expand=True)
    px = img.load()
    dots = tuple((x, y) for y in range(img.height) for x in range(img.width) if px[x, y] > 110)
    return dots, img.width, img.height


def stamp(c, art, cx, cy, colour, move=None):
    dots, w, h = art
    x0, y0 = int(cx - w / 2), int(cy - h / 2)
    for x, y in dots:
        px, py = x + x0, y + y0
        if move:
            px = move(px, py)
        c.dot(px, py, colour)


@functools.lru_cache(maxsize=128)
def face(style, char):
    """A font for the style that can draw this script."""
    code = f"{ord(char):x}"
    for query in (f"{style}:charset={code}", f"sans:charset={code}"):
        try:
            out = subprocess.run(
                ["fc-match", "-f", "%{file}", query],
                capture_output=True, text=True, timeout=1).stdout.strip()
            if out:
                return out
        except (OSError, subprocess.TimeoutExpired):
            return None
    return None


def setup(c, line, style):
    """(words, font, centre x, centre y, width, height) or None if handled."""
    text = line.text.strip()
    if not text or text == "\u266a":
        c.text(line.mid, "\u266a", (255, 255, 255), True)
        return None
    pick = next((ch for ch in text if ord(ch) > 127 and unicodedata.category(ch).startswith("L")),
                next((ch for ch in text if ord(ch) > 127), "a"))
    font = face(style, pick) if Image else None
    height = max(3, line.height - 4)
    if not font or c.cols < 20:  # no Pillow, or too small for big letters
        c.text(line.mid, text[:max(1, c.cols - 2)], (255, 255, 255), True)
        return None
    return text.split(), font, c.cols, line.mid * 4, c.cols * 2, height * 4


# ---- lyric styles -------------------------------------------------------
def mass_text(c, line):
    """One huge gold word at a time, slammed in with a deep red shadow."""
    found = setup(c, line, "sans:black")
    if not found:
        return 1
    words, font, cx, cy, w, h = found
    words = [word.upper() for word in words]
    now, age = schedule(words, line.frac, line.age)
    zoom = round((2.0 - ease(age / 0.16)) * 20) / 20  # drops from twice the size
    art = lettering(words[now], font, max(8, int(w * 0.84 * zoom)), max(8, int(h * 0.72 * zoom)))
    jolt = max(0.0, 1 - age / 0.35) * (4 + 5 * bass(c.bands))
    t = time.monotonic()
    x, y = cx + jolt * math.sin(t * 83), cy + jolt * math.cos(t * 67)
    for depth in (9, 6, 3):  # the block behind the letters
        stamp(c, art, x + depth, y + depth, (90 + (9 - depth) * 18, 10, 0))
    stamp(c, art, x, y, (255, 200, 40))
    return line.height // 2 - 1


def phonk_text(c, line):
    """Hard cuts, split colours and torn slices."""
    found = setup(c, line, "sans:black:italic")
    if not found:
        return 1
    words, font, cx, cy, w, h = found
    words = [word.upper() for word in words]
    now, age = schedule(words, line.frac, line.age)
    art = lettering(words[now], font, int(w * 0.88), int(h * 0.55), (0, -4, 4)[now % 3])
    step = int(time.monotonic() * 14)
    torn = max(0.0, 1 - age / 0.25) + max(0.0, bass(c.bands) - 0.55)

    def tear(x, y):
        roll = zlib.crc32(b"%d %d" % (step, y // 5)) % 9
        return x + int((roll - 4) * 5 * torn) if roll in (0, 1, 7, 8) else x

    split = int(3 + 7 * torn)
    stamp(c, art, cx - split, cy, (255, 0, 70), tear)
    stamp(c, art, cx + split, cy + 2, (0, 240, 255), tear)
    stamp(c, art, cx, cy, (245, 240, 255), tear)
    return line.height // 2 - 1


def feel_good_text(c, line):
    """The build-up in its own warm colours."""
    return build_up(c, line, ((255, 255, 255), (255, 214, 70), (110, 235, 220), (255, 150, 110)))


def build_up(c, line, colours):
    """The line builds up word by word, each one bouncing into place."""
    found = setup(c, line, "sans:bold")
    if not found:
        return 1
    words, font, cx, cy, w, h = found
    now, age = schedule(words, line.frac, line.age)
    first = now - now % 4
    group = words[first:first + 4]
    rows = [group] if len(group) < 3 else [group[:2], group[2:]]
    each, n = h * 0.7 / max(2, len(rows)), first
    for r, row in enumerate(rows):
        arts = [lettering(word, font, int(w * 0.84 / len(row)), int(each * 0.8)) for word in row]
        gap = 10
        x = cx - (sum(a[1] for a in arts) + gap * (len(arts) - 1)) / 2
        y = cy + (r - (len(rows) - 1) / 2) * each
        for art in arts:
            if n <= now:
                since = age if n == now else 1
                drop = (1 - ease(since / 0.35)) * -18 + math.sin(since * 16) * 5 * max(0, 1 - since / 0.5)
                bob = 1.5 * math.sin(time.monotonic() * 3 + n)
                stamp(c, art, x + art[1] / 2, y + drop + bob, colours[n % 4])
            x += art[1] + gap
            n += 1
    return line.height // 2 - 1


def romance_text(c, line):
    """The whole line in an italic serif, written on slowly and floating."""
    found = setup(c, line, "serif:bold:italic")
    if not found:
        return 1
    words, font, cx, cy, w, h = found
    rows = [words]
    if len(" ".join(words)) > 18 and len(words) > 1:
        half = (len(words) + 1) // 2
        rows = [words[:half], words[half:]]
    each = h * 0.7 / max(2, len(rows))
    cy += 3 * math.sin(time.monotonic() * 1.2)
    shown = max(line.frac, min(1.0, line.age / 0.8) * 0.08)
    for r, row in enumerate(rows):
        dots, aw, ah = lettering(" ".join(row), font, int(w * 0.84), int(each * 0.9))
        edge = aw * max(0.0, min(1.0, shown * len(rows) - r))
        written = tuple(d for d in dots if d[0] <= edge)
        stamp(c, (written, aw, ah), cx, cy + (r - (len(rows) - 1) / 2) * each, (255, 226, 235))
    return line.height // 2 - 1


# ---- effects ------------------------------------------------------------
def embers(c, bands, mix):
    """Sparks rising, and speed lines from the middle on the bass."""
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    power = bass(bands)
    for i in range(c.cols * c.rows // 40):
        x = (i * 73.7 + 7 * math.sin(t * 2 + i)) % w
        y = (i * 41.3 - t * (18 + i % 5 * 8) * (1 + power)) % h
        colour = (255, 90 + i % 4 * 40, 0)
        c.dot(int(x), int(y), colour)
        c.dot(int(x), int(y) + 1, colour)
    for i in range(int(60 * max(0.0, power - 0.3))):
        angle = i * 2.39996
        start = 0.75 + (t * 1.8 + i * 0.137) % 0.3
        for k in range(14):
            r = (start + k * 0.012) / 2
            c.dot(int(w / 2 + math.cos(angle) * r * w), int(h / 2 + math.sin(angle) * r * h),
                  (255, 170, 40))


def grid(c, bands, mix):
    """A neon floor racing forward, with glitch blocks."""
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    horizon = int(h * 0.66)
    for n in range(8):
        d = ((n + t * 2.2) % 8) / 8
        y = horizon + int(d * d * (h - horizon))
        for x in range(0, w, 2):
            c.dot(x, y, (int(90 + 165 * d), 0, int(150 - 60 * d)))
    for n in range(-9, 10):
        for y in range(horizon, h, 2):
            d = (y - horizon) / max(1, h - horizon)
            c.dot(int(w / 2 + n * w / 22 * (0.25 + 1.8 * d)), y, (140, 0, 180))
    step, power = int(t * 12), bass(bands)
    for i in range(int(14 * power)):
        seed = zlib.crc32(b"%d %d" % (step, i))
        x, y = seed % w, (seed >> 10) % horizon
        for dx in range(6 + seed % 22):
            c.dot(x + dx, y, (0, 240, 255) if i % 2 else (255, 0, 70))


def confetti(c, bands, mix):
    """Bright confetti drifting down, with the odd sparkle."""
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    colours = ((255, 214, 70), (110, 235, 220), (255, 150, 110), (190, 160, 255))
    for i in range(c.cols * c.rows // 55):
        x = int((i * 61.7 + 9 * math.sin(t * 1.3 + i)) % w)
        y = int((i * 29.9 + t * (7 + i % 4 * 3) * (1 + bass(bands))) % h)
        turn = int(t * 4 + i) % 3
        for k in range(3):
            c.dot(x + k * (turn - 1), y + k, colours[i % 4])
    for i in range(12):
        if math.sin(t * 2 + i * 2.4) > 0.85:
            x, y = int(i * 137.5) % w, int(i * 83.1) % h
            for d in range(-3, 4):
                c.dot(x + d, y, (255, 250, 220))
                c.dot(x, y + d, (255, 250, 220))


HEART = (".##.##.", "#######", "#######", ".#####.", "..###..", "...#...")


def hearts(c, bands, mix):
    """Small hearts floating up through falling petals."""
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    for i in range(max(4, c.cols // 9)):
        x = int((i * 83.3 + 8 * math.sin(t * 0.6 + i)) % w)
        y = int(h - (i * 47.1 + t * (5 + i % 3 * 2)) % (h + 12))
        for dy, row in enumerate(HEART):
            for dx, mark in enumerate(row):
                if mark == "#":
                    c.dot(x + dx, y + dy, (255, 90 + i % 3 * 35, 150))
    for i in range(c.cols * c.rows // 70):
        x = int((i * 53.9 + t * 4 + 12 * math.sin(t * 0.8 + i)) % w)
        y = int((i * 31.7 + t * (4 + i % 3)) % h)
        c.dot(x, y, (255, 190, 210))
        c.dot(x + 1, y + 1, (255, 190, 210))


# preset -> (name of its effect, function)
EFFECT_NAMES = {"mass": ("embers", embers), "phonk": ("neon grid", grid),
                "feel good": ("confetti", confetti), "romance": ("hearts", hearts)}
TEXTS = {"mass": mass_text, "phonk": phonk_text, "feel good": feel_good_text,
         "romance": romance_text}


# ---- frame --------------------------------------------------------------
def letterbox(c, title, mix):
    bar = min(max(2, c.rows // 9), c.rows // 2)
    for y in [*range(bar), *range(c.rows - bar, c.rows)]:
        for x in range(c.cols):
            c.solid.add((x, y))
            c.cells[y][x] = (" ", None, False)
            c.dots.pop((x, y), None)
    if title and bar:
        c.text(c.rows - bar + bar // 2, title[:max(1, c.cols - 4)], mix(0.5))
