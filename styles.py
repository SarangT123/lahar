# Your lahar styles. Keep this file beside lahar.py.
# No imports needed. Names must not clash with built-in ones.


def _hsv_rgb(h, s, v):
    h = h % 1.0
    i = int(h * 6.0)
    f = h * 6.0 - i
    p = v * (1.0 - s)
    q = v * (1.0 - f * s)
    t = v * (1.0 - (1.0 - f) * s)
    r, g, b = ((v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q))[i % 6]
    return (int(r * 255), int(g * 255), int(b * 255))


def _lerp_rgb(c1, c2, t, scale=1.0):
    t = max(0.0, min(1.0, t))
    return (
        int((c1[0] + (c2[0] - c1[0]) * t) * scale),
        int((c1[1] + (c2[1] - c1[1]) * t) * scale),
        int((c1[2] + (c2[2] - c1[2]) * t) * scale),
    )


@text_style("caps")
def caps(c, line):
    line.text = line.text.upper()
    return big_style(c, line)


@text_style("bounce")
def bounce(c, line):
    lift = int(3 * abs(math.sin(time.monotonic() * 4)))
    return big_style(c, line, lambda x, y: y - lift) + 1


@bar_style("skyline")
def skyline(c, bands, mid):
    width = c.cols * 2                   # width in Braille dots
    floor = (mid + 3) * 4                # bottom edge, in dots
    for x in range(4, width - 4):
        u = x / width                    # 0 = left, 1 = right
        h = int(level(bands, u) * 24)    # loudness at this position
        c.dot(x, floor - h, mix(u))


TOPO = {"key": None, "dots": []}


@effect("topo")
def topo(c, bands):
    """Slowly shifting contour lines, like a topographic map."""
    now = time.monotonic()
    key = (c.cols, c.rows, int(now * 8))  # redraw the map 8 times a second
    if key != TOPO["key"]:
        w, h, step = c.cols * 2, c.rows * 4, 4
        t = now * 0.12

        def height(x, y):
            x, y = x / 34, y / 34
            a = math.sin(x + 1.7 * math.sin(y * 0.7 + t))
            b = math.sin(y * 1.3 - 1.5 * math.sin(x * 0.6 - t * 0.8))
            d = math.sin((x + y) * 0.55 + t * 0.6)
            return (a + b + d) * 2.2

        # work out the height on a coarse grid, then fill in between
        grid = [[height(i * step, j * step) for i in range(w // step + 2)]
                for j in range(h // step + 2)]
        level_at = []
        for y in range(h):
            j, fy = y // step, y % step / step
            row = [a + (b - a) * fy for a, b in zip(grid[j], grid[j + 1])]
            level_at.append([math.floor(row[x // step] + (row[x // step + 1] - row[x // step])
                                        * (x % step / step)) for x in range(w)])
        TOPO["key"] = key
        TOPO["dots"] = [(x, y, level_at[y][x]) for y in range(h - 1) for x in range(w - 1)
                        if level_at[y][x] != level_at[y][x + 1]
                        or level_at[y][x] != level_at[y + 1][x]]
    glow = 0.3 + 0.35 * sum(bands) / len(bands)  # brighter when the music is loud
    for x, y, n in TOPO["dots"]:
        c.dot(x, y, mix(x / (c.cols * 2), glow * (1.5 if n % 4 == 0 else 1)))


STARFIELD = {"stars": []}


@effect("warp")
def warp(c, bands):
    """3D starfield (deep cyan to blazing white-amber) with audio-reactive light trails."""
    w, h = c.cols * 2, c.rows * 4
    cx, cy = w / 2, h / 2
    stars = STARFIELD["stars"]
    target = max(40, (w * h) // 320)

    while len(stars) < target:
        stars.append([random.uniform(-1, 1), random.uniform(-1, 1), random.uniform(0.1, 1.0)])
    if len(stars) > target:
        del stars[target:]

    avg = sum(bands) / len(bands) if bands else 0
    low = sum(bands[:max(1, len(bands) // 5)]) / max(1, len(bands) // 5) if bands else 0
    speed = 0.012 + avg * 0.03 + low * 0.045
    trail_steps = 1 + int(low * 5)

    far_col = (60, 145, 255)
    near_col = (255, 235, 195)

    for s in stars:
        for step in range(trail_steps, -1, -1):
            z = s[2] + step * speed * 0.55
            if z <= 0.05:
                continue
            x = int(cx + (s[0] / z) * cx)
            y = int(cy + (s[1] / z) * cy)
            if 0 <= x < w and 0 <= y < h:
                fade = (1.0 - z) * (1.0 - step / (trail_steps + 1.5))
                glow = max(0.12, min(1.0, fade * (0.7 + avg * 0.75)))
                c.dot(x, y, _lerp_rgb(far_col, near_col, 1.0 - z, glow))

        s[2] -= speed
        if s[2] <= 0.05:
            s[0] = random.uniform(-1, 1)
            s[1] = random.uniform(-1, 1)
            s[2] = 1.0


CUBE = {"ax": 0.0, "ay": 0.0, "az": 0.0, "last": None}


@effect("cube")
def cube(c, bands):
    """Rotating 3D wireframe cube with synthwave cyan-to-magenta edges."""
    now = time.monotonic()
    dt = 0.0 if CUBE["last"] is None else min(0.1, now - CUBE["last"])
    CUBE["last"] = now

    w, h = c.cols * 2, c.rows * 4
    cx, cy = w / 2, h / 2

    avg = sum(bands) / len(bands) if bands else 0.0
    low = sum(bands[:max(1, len(bands) // 5)]) / max(1, len(bands) // 5) if bands else 0.0

    CUBE["ax"] += dt * (0.55 + avg * 1.4)
    CUBE["ay"] += dt * (0.85 + avg * 1.8)
    CUBE["az"] += dt * (0.25 + low * 1.0)

    sx, cx_r = math.sin(CUBE["ax"]), math.cos(CUBE["ax"])
    sy, cy_r = math.sin(CUBE["ay"]), math.cos(CUBE["ay"])
    sz, cz_r = math.sin(CUBE["az"]), math.cos(CUBE["az"])

    verts = (
        (-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
        (-1, -1, 1),  (1, -1, 1),  (1, 1, 1),  (-1, 1, 1),
    )
    edges = (
        (0, 1), (1, 2), (2, 3), (3, 0),
        (4, 5), (5, 6), (6, 7), (7, 4),
        (0, 4), (1, 5), (2, 6), (3, 7),
    )

    scale = min(w, h) * (0.38 + low * 0.22)
    dist = 3.2
    proj = []
    for x, y, z in verts:
        y, z = y * cx_r - z * sx, y * sx + z * cx_r
        x, z = x * cy_r + z * sy, -x * sy + z * cy_r
        x, y = x * cz_r - y * sz, x * sz + y * cz_r

        p = dist / (dist + z)
        proj.append((cx + x * scale * p, cy + y * scale * p, z))

    glow = min(1.0, 0.58 + avg * 0.55 + low * 0.4)
    c_cyan = (0, 240, 255)
    c_mag = (255, 50, 200)
    for i, j in edges:
        x0, y0, z0 = proj[i]
        x1, y1, z1 = proj[j]
        steps = max(1, int(max(abs(x1 - x0), abs(y1 - y0))))
        for s in range(steps + 1):
            t = s / steps
            x = int(x0 + (x1 - x0) * t)
            y = int(y0 + (y1 - y0) * t)
            if 0 <= x < w and 0 <= y < h:
                z = z0 + (z1 - z0) * t
                depth = max(0.28, min(1.0, 1.0 - (z + 1.7) / 3.4))
                c.dot(x, y, _lerp_rgb(c_cyan, c_mag, x / w, glow * depth))


TESS = {"a": 0.0, "b": 0.0, "c": 0.0, "last": None}


@effect("tesseract")
def tesseract(c, bands):
    """4D hypercube with electric acid-green, violet, and magenta edges."""
    now = time.monotonic()
    dt = 0.0 if TESS["last"] is None else min(0.1, now - TESS["last"])
    TESS["last"] = now

    w, h = c.cols * 2, c.rows * 4
    cx, cy = w / 2, h / 2

    avg = sum(bands) / len(bands) if bands else 0.0
    low = sum(bands[:max(1, len(bands) // 5)]) / max(1, len(bands) // 5) if bands else 0.0

    TESS["a"] += dt * (0.45 + avg * 1.1)
    TESS["b"] += dt * (0.65 + avg * 1.3)
    TESS["c"] += dt * (0.35 + low * 1.0)

    sa, ca = math.sin(TESS["a"]), math.cos(TESS["a"])
    sb, cb = math.sin(TESS["b"]), math.cos(TESS["b"])
    sc, cc = math.sin(TESS["c"]), math.cos(TESS["c"])

    verts = [(1 if i & 1 else -1, 1 if i & 2 else -1,
              1 if i & 4 else -1, 1 if i & 8 else -1) for i in range(16)]
    edges = [(i, i ^ (1 << bit)) for i in range(16) for bit in range(4) if not (i & (1 << bit))]

    scale = min(w, h) * (0.36 + low * 0.18)
    w_dist, z_dist = 3.2, 3.6
    proj = []
    for x, y, z, vw in verts:
        x, vw = x * ca - vw * sa, x * sa + vw * ca
        x, z = x * cb + z * sb, -x * sb + z * cb
        y, z = y * cc - z * sc, y * sc + z * cc

        p4 = 2.0 / (w_dist - vw)
        x3, y3, z3 = x * p4, y * p4, z * p4
        p3 = z_dist / (z_dist + z3)
        proj.append((cx + x3 * scale * p3, cy + y3 * scale * p3, z3, vw))

    glow = min(1.0, 0.58 + avg * 0.6 + low * 0.35)
    c_inner = (255, 65, 195)
    c_outer = (85, 255, 170)
    for i, j in edges:
        x0, y0, z0, w0 = proj[i]
        x1, y1, z1, w1 = proj[j]
        steps = max(1, int(max(abs(x1 - x0), abs(y1 - y0))))
        for s in range(steps + 1):
            t = s / steps
            x = int(x0 + (x1 - x0) * t)
            y = int(y0 + (y1 - y0) * t)
            if 0 <= x < w and 0 <= y < h:
                z = z0 + (z1 - z0) * t
                vw = w0 + (w1 - w0) * t
                depth = max(0.28, min(1.0, 1.0 - (z + 2.0) / 4.0))
                w_mix = max(0.0, min(1.0, (vw + 1.5) / 3.0))
                c.dot(x, y, _lerp_rgb(c_inner, c_outer, w_mix, glow * depth))


TORUS = {"ax": 0.0, "az": 0.0, "last": None}


@effect("torus")
def torus(c, bands):
    """3D spinning rainbow torus whose radius ripples with the audio spectrum."""
    now = time.monotonic()
    dt = 0.0 if TORUS["last"] is None else min(0.1, now - TORUS["last"])
    TORUS["last"] = now

    w, h = c.cols * 2, c.rows * 4
    cx, cy = w / 2, h / 2

    avg = sum(bands) / len(bands) if bands else 0.0
    low = sum(bands[:max(1, len(bands) // 5)]) / max(1, len(bands) // 5) if bands else 0.0

    TORUS["ax"] += dt * (0.6 + avg * 1.4)
    TORUS["az"] += dt * (0.4 + low * 1.0)
    sax, cax = math.sin(TORUS["ax"]), math.cos(TORUS["ax"])
    saz, caz = math.sin(TORUS["az"]), math.cos(TORUS["az"])

    scale = min(w, h) * 0.42
    R, r_base = 1.0, 0.42
    dist = 3.2
    glow = min(1.0, 0.58 + avg * 0.65)
    hue_shift = now * 0.12

    rings_n, segs = 28, 16
    for i in range(rings_n):
        theta = (i / rings_n) * math.tau
        ct, st = math.cos(theta), math.sin(theta)
        u = i / rings_n
        band_val = level(bands, u)
        r = r_base + band_val * 0.28
        for j in range(segs):
            phi = (j / segs) * math.tau
            cp, sp = math.cos(phi), math.sin(phi)

            x = (R + r * cp) * ct
            y = (R + r * cp) * st
            z = r * sp

            y, z = y * cax - z * sax, y * sax + z * cax
            x, y = x * caz - y * saz, x * saz + y * caz

            p = dist / (dist + z)
            px = int(cx + x * scale * p)
            py = int(cy + y * scale * p)
            if 0 <= px < w and 0 <= py < h:
                depth = max(0.24, min(1.0, 1.0 - (z + 1.6) / 3.2))
                sat = max(0.25, 1.0 - band_val * 0.55)
                c.dot(px, py, _hsv_rgb(u + hue_shift, sat, min(1.0, glow * depth)))


LORENZ = {"pts": [], "angle": 0.0, "last": None}


@effect("lorenz")
def lorenz(c, bands):
    """3D chaotic Lorenz attractor with a plasma comet tail (indigo -> magenta -> orange -> white)."""
    now = time.monotonic()
    dt = 0.0 if LORENZ["last"] is None else min(0.05, now - LORENZ["last"])
    LORENZ["last"] = now

    w, h = c.cols * 2, c.rows * 4
    cx, cy = w / 2, h / 2

    avg = sum(bands) / len(bands) if bands else 0.0
    low = sum(bands[:max(1, len(bands) // 5)]) / max(1, len(bands) // 5) if bands else 0.0

    pts = LORENZ["pts"]
    if not pts:
        x, y, z = 0.1, 0.0, 0.0
        sigma, rho, beta = 10.0, 28.0, 8.0 / 3.0
        sim_dt = 0.006
        for _ in range(1400):
            dx = sigma * (y - x)
            dy = x * (rho - z) - y
            dz = x * y - beta * z
            x, y, z = x + dx * sim_dt, y + dy * sim_dt, z + dz * sim_dt
            pts.append((x, y, z - 25.0))

    steps = 2 + int(avg * 10 + low * 12)
    sigma, rho, beta = 10.0, 28.0 + low * 8.0, 8.0 / 3.0
    sim_dt = 0.006
    x, y, z = pts[-1][0], pts[-1][1], pts[-1][2] + 25.0
    for _ in range(steps):
        dx = sigma * (y - x)
        dy = x * (rho - z) - y
        dz = x * y - beta * z
        x, y, z = x + dx * sim_dt, y + dy * sim_dt, z + dz * sim_dt
        if abs(x) > 100 or abs(y) > 100 or abs(z) > 100:
            x, y, z = 0.1, 0.0, 25.0
        pts.append((x, y, z - 25.0))
    if len(pts) > 1400:
        del pts[:len(pts) - 1400]

    LORENZ["angle"] += dt * (0.35 + avg * 0.9)
    ay = LORENZ["angle"]
    ax = 0.45 + 0.35 * math.sin(ay * 0.5)
    say, cay = math.sin(ay), math.cos(ay)
    sax, cax = math.sin(ax), math.cos(ax)

    scale = min(w, h) * (0.022 + low * 0.006)
    dist = 62.0
    n = len(pts)

    c_tail = (75, 45, 220)
    c_mid = (255, 65, 165)
    c_hot = (255, 220, 120)

    for i, (px, py, pz) in enumerate(pts):
        u = i / n
        ripple = 1.0 + level(bands, u) * 0.22
        rx, ry, rz = px * ripple, py * ripple, pz * ripple

        tx, tz = rx * cay + rz * say, -rx * say + rz * cay
        ty, tz = ry * cax - tz * sax, ry * sax + tz * cax

        p = dist / (dist + tz + 28.0)
        sx = int(cx + tx * scale * p)
        sy = int(cy + ty * scale * p)
        if 0 <= sx < w and 0 <= sy < h:
            glow = min(1.0, (u ** 1.3) * (0.6 + avg * 0.75))
            if u < 0.55:
                col = _lerp_rgb(c_tail, c_mid, u / 0.55, glow)
            else:
                col = _lerp_rgb(c_mid, c_hot, (u - 0.55) / 0.45, glow)
            c.dot(sx, sy, col)


RINGS = {"pts": [], "angle": 0.0, "last": None}


@effect("rings")
def rings(c, bands):
    """3D perspective disc of glowing concentric particle rings (amber, ice blue, white)."""
    now = time.monotonic()
    dt = 0.0 if RINGS["last"] is None else min(0.05, now - RINGS["last"])
    RINGS["last"] = now

    w, h = c.cols * 2, c.rows * 4
    cx, cy = w / 2, h / 2

    avg = sum(bands) / len(bands) if bands else 0.0
    low = sum(bands[:max(1, len(bands) // 5)]) / max(1, len(bands) // 5) if bands else 0.0

    # precompute particle layout once: (radius, theta, ring_u, phase, color_kind)
    pts = RINGS["pts"]
    if not pts:
        num_rings = 9
        for r_idx in range(1, num_rings + 1):
            r_base = r_idx / num_rings
            count = 36 + r_idx * 30
            for i in range(count):
                seed = r_idx * 97.3 + i * 13.7
                j_r = (math.sin(seed * 12.9898) * 43758.5453) % 1.0 - 0.5
                j_a = (math.sin(seed * 78.233) * 43758.5453) % 1.0 - 0.5
                phase = (math.sin(seed * 39.425) * 43758.5453) % 1.0
                kind = (math.sin(seed * 61.17) * 43758.5453) % 1.0
                theta = (i / count) * math.tau + j_a * (0.38 / r_base)
                r = r_base + j_r * 0.08
                pts.append((r, theta, r_base, phase, kind))

    RINGS["angle"] += dt * (0.16 + avg * 0.42)
    rot = RINGS["angle"]

    scale_x = min(w, h) * 0.88
    tilt = 0.34
    dist = 2.6
    wave_phase = now * 3.6

    amber = (255, 185, 95)
    ice = (115, 200, 255)
    white = (255, 248, 235)

    for r, theta, u, phase, kind in pts:
        a = theta + rot
        band_val = level(bands, u)
        wave = math.sin(r * 14.0 - wave_phase)
        y_lift = (wave * 0.045 + band_val * 0.16) * (1.0 - u * 0.5)

        x3 = r * math.cos(a)
        z3 = r * math.sin(a)
        y3 = y_lift

        p = dist / (dist + z3 * 1.1 + 1.0)
        sx = int(cx + x3 * scale_x * p)
        sy = int(cy + (z3 * tilt - y3) * scale_x * p)

        if 0 <= sx < w and 0 <= sy < h:
            crest = 0.5 + 0.5 * math.sin(r * 14.0 - wave_phase + phase * 6.0)
            edge_fade = 1.0 - (u ** 1.55) * 0.78
            glow = max(0.10, min(1.0, edge_fade * (0.34 + crest * 0.48 + band_val * 0.6 + low * 0.2)))

            if kind < 0.42:
                br, bg, bb = amber
            elif kind < 0.82:
                br, bg, bb = ice
            else:
                br, bg, bb = white

            hot = max(0.0, min(1.0, (crest - 0.55) * 1.5 + (1.0 - u) * 0.28 + band_val * 0.35))
            rr = int((br + (white[0] - br) * hot) * glow)
            gg = int((bg + (white[1] - bg) * hot) * glow)
            bb = int((bb + (white[2] - bb) * hot) * glow)

            c.dot(sx, sy, (rr, gg, bb))


TERRAIN = {"scroll": 0.0, "last": None}


@effect("terrain")
def terrain(c, bands):
    """3D triangulated wireframe landscape (cyan flanks, violet valley, hot magenta peaks)."""
    now = time.monotonic()
    dt = 0.0 if TERRAIN["last"] is None else min(0.05, now - TERRAIN["last"])
    TERRAIN["last"] = now

    w, h = c.cols * 2, c.rows * 4
    cx, cy = w / 2, h * 0.56

    avg = sum(bands) / len(bands) if bands else 0.0
    low = sum(bands[:max(1, len(bands) // 5)]) / max(1, len(bands) // 5) if bands else 0.0

    TERRAIN["scroll"] += dt * (1.2 + avg * 2.4 + low * 1.8)
    scroll = TERRAIN["scroll"]

    # grid resolution (keeps terminal rendering fast and crisp)
    nx, nz = 22, 18
    fov = min(w, h) * 0.92
    cam_y = 2.6

    # palette matching the image
    c_violet = (120, 40, 210)
    c_magenta = (255, 65, 225)
    c_cyan = (60, 225, 255)
    c_white = (245, 230, 255)

    # build 3D grid and project to screen coordinates
    grid = []
    for j in range(nz):
        row = []
        # z goes from near (1.2) to far (12.0)
        z_norm = j / (nz - 1)
        z = 1.4 + z_norm * 10.5
        world_z = z + scroll
        for i in range(nx):
            x_norm = (i / (nx - 1)) * 2.0 - 1.0   # -1 left .. +1 right
            x = x_norm * 7.8

            # center ridge + side rolling waves
            band_u = abs(x_norm)
            band_val = level(bands, min(1.0, band_u))
            ridge = math.exp(-(x_norm * 1.45) ** 2) * (1.25 + low * 1.1)
            waves = (
                math.sin(x * 0.9 + world_z * 0.55) * 0.55
                + math.cos(x * 0.45 - world_z * 0.8) * 0.45
                + math.sin((x + world_z) * 0.6) * 0.35
            )
            y = ridge + waves * (0.55 + band_val * 0.85)

            # perspective projection
            p = fov / (z + 1.8)
            sx = cx + x * p * 0.48
            sy = cy + (cam_y - y) * p * 0.42
            row.append((sx, sy, x_norm, y, z_norm))
        grid.append(row)

    def draw_edge(p0, p1):
        x0, y0, xn0, h0, zn0 = p0
        x1, y1, xn1, h1, zn1 = p1
        steps = max(1, int(max(abs(x1 - x0), abs(y1 - y0))))
        if steps > 120:
            return
        for s in range(steps + 1):
            t = s / steps
            x = int(x0 + (x1 - x0) * t)
            y = int(y0 + (y1 - y0) * t)
            if 0 <= x < w and 0 <= y < h:
                xn = xn0 + (xn1 - xn0) * t
                hv = h0 + (h1 - h0) * t
                zn = zn0 + (zn1 - zn0) * t

                # side-to-center color blend: cyan on flanks, violet/magenta in center
                edge_t = max(0.0, min(1.0, (abs(xn) - 0.18) / 0.58))
                peak_t = max(0.0, min(1.0, (hv - 0.25) / 1.45))

                center_col = _lerp_rgb(c_violet, c_magenta, peak_t)
                base_col = _lerp_rgb(center_col, c_cyan, edge_t)
                # white-hot glow along highest crests and far horizon ridge
                hot = max(0.0, min(1.0, (peak_t - 0.6) * 1.4 + (zn * 0.35 if abs(xn) > 0.35 else 0.0)))
                fade = max(0.22, min(1.0, (1.0 - zn * 0.35) * (0.58 + avg * 0.55)))
                c.dot(x, y, _lerp_rgb(base_col, c_white, hot * 0.65, fade))

    # draw triangulated wireframe mesh (horizontal, vertical, and diagonal edges)
    for j in range(nz):
        for i in range(nx):
            p = grid[j][i]
            if i + 1 < nx:
                draw_edge(p, grid[j][i + 1])
            if j + 1 < nz:
                draw_edge(p, grid[j + 1][i])
                if i + 1 < nx:
                    draw_edge(p, grid[j + 1][i + 1])



ORBITAL = {"idx": 0, "last_switch": None, "pts": [], "cache_key": None, "ax": 0.4, "ay": 0.0, "last": None}


@effect("orbital")
def orbital(c, bands):
    """3D rotating Monte Carlo electron cloud of hydrogen orbitals (+ amber / - cyan lobes)."""
    now = time.monotonic()
    dt = 0.0 if ORBITAL["last"] is None else min(0.05, now - ORBITAL["last"])
    ORBITAL["last"] = now
    if ORBITAL["last_switch"] is None:
        ORBITAL["last_switch"] = now

    w, h = c.cols * 2, c.rows * 4
    cx, cy = w / 2, h / 2

    avg = sum(bands) / len(bands) if bands else 0.0
    low = sum(bands[:max(1, len(bands) // 5)]) / max(1, len(bands) // 5) if bands else 0.0

    # cycle through iconic 3D shapes every 7 seconds
    orbitals = (
        (2, 1, 0),   # 2pz dumbbell
        (3, 2, 0),   # 3dz² dumbbell + donut ring
        (3, 2, 1),   # 3dxz 4-leaf clover
        (3, 1, 0),   # 3pz nested dumbbell
        (4, 3, 0),   # 4fz³ dumbbell + 2 rings
        (4, 2, 0),   # 4dz² multi-shell donut
    )
    if now - ORBITAL["last_switch"] > 7.0:
        ORBITAL["idx"] = (ORBITAL["idx"] + 1) % len(orbitals)
        ORBITAL["last_switch"] = now

    n, l, m = orbitals[ORBITAL["idx"]]

    def laguerre(k, alpha, x):
        if k == 0:
            return 1.0
        if k == 1:
            return 1.0 + alpha - x
        L0, L1 = 1.0, 1.0 + alpha - x
        for i in range(2, k + 1):
            L0, L1 = L1, ((2 * i - 1 + alpha - x) * L1 - (i - 1 + alpha) * L0) / i
        return L1

    def legendre(ll, mm, x):
        mm = abs(mm)
        pmm = 1.0
        if mm > 0:
            somx2 = math.sqrt(max(0.0, 1.0 - x * x))
            fact = 1.0
            for _ in range(mm):
                pmm *= -fact * somx2
                fact += 2.0
        if ll == mm:
            return pmm
        pmmp1 = x * (2 * mm + 1) * pmm
        if ll == mm + 1:
            return pmmp1
        pll = 0.0
        for i in range(mm + 2, ll + 1):
            pll = ((2 * i - 1) * x * pmmp1 - (i + mm - 1) * pmm) / (i - mm)
            pmm, pmmp1 = pmmp1, pll
        return pll

    # build 3D point cloud once per orbital via deterministic rejection sampling
    if ORBITAL["cache_key"] != (n, l, m):
        r_max = 1.65 * (n * n) + 5.0
        target = 1500
        pts = []
        # find rough peak probability so rejection sampling is fast
        max_p = 1e-9
        for i in range(1, 30):
            rr = (i / 30.0) * r_max
            rho = (2.0 * rr) / n
            rad = math.exp(-rho * 0.5) * (rho ** l) * laguerre(n - l - 1, 2 * l + 1, rho)
            for j in range(12):
                ct = -1.0 + 2.0 * (j / 11.0)
                ang = legendre(l, m, ct)
                p = (rad * ang) ** 2
                if p > max_p:
                    max_p = p

        seed = 1337 + n * 101 + l * 31 + m * 7
        def rnd():
            nonlocal seed
            seed = (seed * 1664525 + 1013904223) & 0xFFFFFFFF
            return seed / 4294967296.0

        attempts = 0
        while len(pts) < target and attempts < 45000:
            attempts += 1
            x = (rnd() * 2.0 - 1.0) * r_max
            y = (rnd() * 2.0 - 1.0) * r_max
            z = (rnd() * 2.0 - 1.0) * r_max
            r = math.sqrt(x * x + y * y + z * z)
            if r < 1e-5 or r > r_max:
                continue
            cos_t = z / r
            rho = (2.0 * r) / n
            rad = math.exp(-rho * 0.5) * (rho ** l) * laguerre(n - l - 1, 2 * l + 1, rho)
            ang = legendre(l, m, cos_t)
            phi = math.atan2(y, x)
            psi = rad * ang * (math.cos(m * phi) if m >= 0 else math.sin(-m * phi))
            prob = psi * psi
            # mild gamma boost so outer shells stay well populated
            if rnd() < (prob / max_p) ** 0.55:
                sign = 1 if psi >= 0 else -1
                pts.append((x / r_max, y / r_max, z / r_max, sign))

        ORBITAL["pts"] = pts
        ORBITAL["cache_key"] = (n, l, m)

    # smoothly tumble in 3D space, speeding up with the music
    ORBITAL["ay"] += dt * (0.55 + avg * 1.1)
    ORBITAL["ax"] = 0.45 + 0.35 * math.sin(now * 0.5)
    say, cay = math.sin(ORBITAL["ay"]), math.cos(ORBITAL["ay"])
    sax, cax = math.sin(ORBITAL["ax"]), math.cos(ORBITAL["ax"])

    scale = min(w, h) * (0.58 + low * 0.16)
    dist = 2.6

    # + phase lobe: warm amber/gold, - phase lobe: electric cyan/blue
    c_pos = (255, 165, 55)
    c_neg = (65, 200, 255)
    c_hot = (255, 252, 240)

    # draw 3D axis crosshairs subtly through the nucleus
    axis_col = (70, 75, 105)
    for ax_v in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
        for s in range(-8, 9, 2):
            f = s / 10.0
            rx, ry, rz = ax_v[0] * f, ax_v[1] * f, ax_v[2] * f
            tx, tz = rx * cay + rz * say, -rx * say + rz * cay
            ty, tz = ry * cax - tz * sax, ry * sax + tz * cax
            p = dist / (dist + tz + 1.0)
            sx = int(cx + tx * scale * p)
            sy = int(cy + ty * scale * p)
            if 0 <= sx < w and 0 <= sy < h:
                c.dot(sx, sy, axis_col)

    # project & draw the 3D electron cloud
    bright = 0.65 + avg * 0.55 + low * 0.35
    for x, y, z, sign in ORBITAL["pts"]:
        # rotate Y then X
        tx, tz = x * cay + z * say, -x * say + z * cay
        ty, tz = y * cax - tz * sax, y * sax + tz * cax

        p = dist / (dist + tz + 1.0)
        sx = int(cx + tx * scale * p)
        sy = int(cy + ty * scale * p)
        if 0 <= sx < w and 0 <= sy < h:
            depth = max(0.22, min(1.0, 1.0 - (tz + 1.0) / 2.2))
            base = c_pos if sign > 0 else c_neg
            hot = max(0.0, (depth - 0.62) * 1.4)
            c.dot(sx, sy, _lerp_rgb(base, c_hot, hot, min(1.0, depth * bright)))

    # tiny bright nucleus right at the origin
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            if dx * dx + dy * dy <= 1:
                nx_p, ny_p = int(cx + dx), int(cy + dy)
                if 0 <= nx_p < w and 0 <= ny_p < h:
                    c.dot(nx_p, ny_p, c_hot)
