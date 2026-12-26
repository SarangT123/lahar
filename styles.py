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


# ---- lyric styles that move dots --------------------------------------
def _rnd(*n):
    """A repeatable 0..1 value for some numbers, so shapes don't jitter."""
    v = math.sin(sum(a * b for a, b in zip(n, (12.9898, 78.233, 37.719)))) * 43758.5453
    return v % 1.0


def _lyric(c, line):
    """Lay the line out as big_style does: ([(x, y, order)], half), or None."""
    big = big_text(line.text, c.cols * 2 - 8, max(0, line.height - 4) * 4,
                   yatra_face(line.text))
    if not big:
        return None
    dots, bw, bh = big
    half = bh // 8 + 1
    for key in [k for k in c.dots if line.mid - half <= k[1] <= line.mid + half]:
        del c.dots[key]
    y0 = line.mid * 4 - bh // 2
    return [(x + 4, y + y0, o) for x, y, o in dots], half


def _ink(c, x, order, frac):
    return mix(x / (c.cols * 2)) if order <= frac else UNLIT


_LEAVING = {}


def _leaving(name, line, dots):
    """The previous line's dots and how long ago it was replaced."""
    now = time.monotonic()
    s = _LEAVING.setdefault(name, {"text": None, "dots": [], "old": [], "at": 0.0})
    if s["text"] != line.text:
        s["old"], s["at"], s["text"] = s["dots"], now, line.text
    s["dots"] = dots
    return s["old"], now - s["at"]


@text_style("ink bleed")
def ink_bleed(c, line):
    laid = _lyric(c, line)
    if not laid:
        return plain_text(c, line)
    dots, half = laid
    spread = line.age / 0.9
    for x, y, o in dots:
        seed_x = (x // 14) * 14 + 7
        seed_y = line.mid * 4 + (_rnd(x // 14, 3) - 0.5) * half * 4
        need = math.hypot(x - seed_x, y - seed_y) / (half * 5 + 8) + 0.15 * _rnd(x, y)
        if need <= spread:
            c.dot(x, y, _ink(c, x, o, line.frac))
    return half


@text_style("smoke")
def smoke(c, line):
    laid = _lyric(c, line)
    if not laid:
        return plain_text(c, line)
    dots, half = laid
    old, t = _leaving("smoke", line, dots)
    if t < 1.4:
        for x, y, _ in old:
            r = _rnd(x, y)
            if r > t / 1.4:  # thins out as it rises
                c.dot(int(x + 6 * t * math.sin(y * 0.15 + t * 4 + r * 3)),
                      int(y - t * (10 + 22 * r)), mix(x / (c.cols * 2), 0.7 * (1 - t / 1.4)))
    for x, y, o in dots:
        if _rnd(y, x) <= line.age / 0.5:
            c.dot(x, y, _ink(c, x, o, line.frac))
    return half


@text_style("neon sign")
def neon_sign(c, line):
    laid = _lyric(c, line)
    if not laid:
        return plain_text(c, line)
    dots, half = laid
    tick = int(time.monotonic() * 9)
    for x, y, o in dots:
        tube = x // 9  # roughly one letter wide
        on = line.age > _rnd(tube, 1) * 0.5
        stutter = _rnd(tube, tick // 3) > 0.985 and tick % 2
        c.dot(x, y, _ink(c, x, o, line.frac) if on and not stutter else
              tuple(v // 2 for v in UNLIT))
    return half


@text_style("handwriting")
def handwriting(c, line):
    laid = _lyric(c, line)
    if not laid:
        return plain_text(c, line)
    dots, half = laid
    top = line.mid * 4 - half * 4
    for x, y, o in dots:
        when = o + 0.04 * (y - top) / (half * 8)  # the pen runs downwards
        if when <= line.frac * 1.05:
            fresh = line.frac * 1.05 - when < 0.025 and line.frac < 1
            c.dot(x, y, WHITE if fresh else mix(x / (c.cols * 2)))
    return half


@text_style("shatter")
def shatter(c, line):
    laid = _lyric(c, line)
    if not laid:
        return plain_text(c, line)
    dots, half = laid
    old, t = _leaving("shatter", line, dots)
    if t < 1.0:
        for x, y, _ in old:
            sx, sy = x // 7, (y + x // 3) // 7  # slanted shards
            c.dot(int(x + (_rnd(sx, sy) - 0.5) * 50 * t),
                  int(y - 25 * _rnd(sy, sx) * t + 110 * t * t),
                  mix(x / (c.cols * 2), 1 - t * 0.7))
    if line.age > 0.15 or not old:
        for x, y, o in dots:
            c.dot(x, y, _ink(c, x, o, line.frac))
    return half


# ---- scenery ----------------------------------------------------------
_SMOOTH = {}


def _loud(name, value, rate=0.15):
    v = _SMOOTH.get(name, 0.0)
    _SMOOTH[name] = v + (value - v) * rate
    return _SMOOTH[name]


@effect("aurora")
def aurora(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    for k in range(3):
        for x in range(k, w, 2):
            u = x / w
            top = h * (0.08 + 0.13 * k) + h * 0.09 * math.sin(u * 7 + t * 0.4 + k * 2)
            long = int(h * (0.12 + 0.3 * level(bands, u)) * (0.7 + 0.3 * math.sin(u * 23 - t + k)))
            for d in range(0, long, 2):
                if _rnd(x, d, k) > d / max(1, long):
                    c.dot(x, int(top + d), mix((k / 2 + u) % 1, 0.75 * (1 - d / long)))


@effect("lanterns")
def lanterns(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    count = 7 + int(_loud("lanterns", sum(bands) / len(bands), 0.04) * 25)
    shape = ((1, 0), (2, 0), (3, 0), (0, 1), (4, 1), (0, 2), (2, 2), (4, 2),
             (0, 3), (4, 3), (1, 4), (2, 4), (3, 4), (2, 6))
    for i in range(min(count, 28)):
        x = int(_rnd(i, 2) * w + 5 * math.sin(t * 0.5 + i))
        y = int(h - (t * (3 + 4 * _rnd(i, 5)) + _rnd(i, 7) * h) % (h + 10))
        glow = 0.6 + 0.15 * math.sin(t * 2 + i)
        for dx, dy in shape:
            c.dot(x + dx, y + dy, (int(255 * glow), int(150 * glow), int(60 * glow)))


@effect("ocean")
def ocean(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    swell = 2 + h * 0.07 * _loud("ocean", sum(bands) / len(bands), 0.1)
    for k in range(4):  # far to near
        base = h * (0.66 + 0.09 * k)
        for x in range(w):
            y = int(base + swell * (0.5 + k * 0.2) * math.sin(x * 0.05 + t * (0.6 + k * 0.3) + k * 1.7)
                    + 2 * math.sin(x * 0.13 - t * 1.3 + k))
            colour = (30 + 15 * k, 90 + 30 * k, 150 + 25 * k)
            c.dot(x, y, colour)
            for d in range(3, 10, 3):
                if (x + d * 2 + k) % 5 == 0:
                    c.dot(x, y + d, colour)


_PETALS = {"last": None, "drift": 0.0}


@effect("petals")
def petals(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    dt = 0.0 if _PETALS["last"] is None else min(0.1, t - _PETALS["last"])
    _PETALS["last"] = t
    gust = _loud("petals", max(0.0, sum(bands[:6]) / 6 - 0.45), 0.2)
    _PETALS["drift"] += dt * (4 + 90 * gust)
    for i in range(c.cols * c.rows // 90):
        x = int((_rnd(i, 1) * w + _PETALS["drift"] * (0.6 + _rnd(i, 4))
                 + 6 * math.sin(t + i)) % w)
        y = int((_rnd(i, 2) * h + t * (4 + 5 * _rnd(i, 3))) % h)
        a = t * (1.5 + _rnd(i, 6)) + i
        for r in (-1.5, -0.5, 0.5, 1.5):
            c.dot(int(x + r * math.cos(a)), int(y + r * math.sin(a)),
                  (240, 150 + i % 3 * 25, 180 + i % 3 * 15))
        c.dot(x, y + 1, (240, 165, 190))


@effect("city")
def city(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4
    x, i = 0, 0
    while x < w:
        wide = 10 + int(_rnd(i, 1) * 12)
        tall = int(h * (0.12 + 0.28 * _rnd(i, 2)))
        for y in range(h - tall, h, 2):
            c.dot(x, y, (80, 90, 130))
            c.dot(x + wide - 2, y, (80, 90, 130))
        for px in range(x, x + wide - 1):
            c.dot(px, h - tall, (80, 90, 130))
        lit = level(bands, x / w)
        for wx in range(x + 3, x + wide - 4, 4):
            for wy in range(h - tall + 4, h - 2, 5):
                if _rnd(wx, wy, int(t / 3 + _rnd(wy, wx))) < 0.08 + lit * 0.8:
                    for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):
                        c.dot(wx + dx, wy + dy, (255, 205, 110))
        x, i = x + wide, i + 1


_KOI = {"rings": [], "low": 0.0, "at": 0.0}


@effect("koi")
def koi(c, bands):
    t, w, h = time.monotonic(), c.cols * 2, c.rows * 4

    def swim(i, when):
        a = when * (0.16 + 0.025 * i) + i * 2.3
        return (w * (0.5 + 0.4 * math.sin(a)),
                h * (0.5 + 0.38 * math.sin(a * 1.7 + i)))

    low = sum(bands[:6]) / 6
    if low - _KOI["low"] > 0.12 and t - _KOI["at"] > 0.6:  # a beat
        _KOI["at"] = t
        _KOI["rings"].append((*swim(len(_KOI["rings"]) % 4, t), t))
    _KOI["low"] = low
    _KOI["rings"] = [r for r in _KOI["rings"] if t - r[2] < 2.5]
    for x, y, born in _KOI["rings"]:
        age = t - born
        for k in range(70):
            c.dot(int(x + age * 18 * math.cos(k * math.tau / 70)),
                  int(y + age * 18 * math.sin(k * math.tau / 70)),
                  mix(x / w, 0.7 * (1 - age / 2.5)))
    for i in range(4):
        colour = ((245, 120, 50), (235, 235, 225), (230, 80, 60), (250, 180, 70))[i]
        for part in range(12):
            x, y = swim(i, t - part * 0.16)
            y += math.sin(t * 5 - part * 0.7 + i) * part * 0.2  # tail wag
            r = max(0.0, 3.2 - abs(part - 2) * 0.35) if part < 10 else part - 8
            for k in range(14):
                c.dot(int(x + r * math.cos(k * math.tau / 14)),
                      int(y + r * math.sin(k * math.tau / 14)), colour)


@text_style("pop")
def pop(c, line):
    """Like feel good, in the theme's colours."""
    found = edit.setup(c, line, "sans:bold")
    if not found:
        return plain_text(c, line)
    words, font, cx, cy, w, h = found
    now, age = edit.schedule(words, line.frac, line.age)
    first = now - now % 4
    group = words[first:first + 4]
    rows = [group] if len(group) < 3 else [group[:2], group[2:]]
    each, n = h * 0.7 / max(2, len(rows)), first
    for r, row in enumerate(rows):
        arts = [edit.lettering(word, font, int(w * 0.84 / len(row)), int(each * 0.8))
                for word in row]
        x = cx - (sum(a[1] for a in arts) + 10 * (len(arts) - 1)) / 2
        y = cy + (r - (len(rows) - 1) / 2) * each
        for art in arts:
            if n <= now:
                since = age if n == now else 1
                drop = ((1 - edit.ease(since / 0.35)) * -18
                        + math.sin(since * 16) * 5 * max(0, 1 - since / 0.5))
                bob = 1.5 * math.sin(time.monotonic() * 3 + n)
                edit.stamp(c, art, x + art[1] / 2, y + drop + bob, mix(n % 4 / 3))
            x += art[1] + 10
            n += 1
    return line.height // 2 - 1


_SPOT = {"x": None, "y": 0.0, "last": 0.0}


@text_style("spotlight")
def spotlight(c, line):
    """A dark stage, and a soft beam that follows the singing."""
    big = big_text(line.text, c.cols * 2 - 8, max(0, line.height - 4) * 4,
                   yatra_face(line.text))
    if not big:
        return plain_text(c, line)
    dots, bw, bh = big
    y0 = line.mid * 4 - bh // 2
    c.dots.clear()  # lights out: drop the effect behind

    here = [d for d in dots if abs(d[2] - line.frac) < 0.05] or \
        [min(dots, key=lambda d: abs(d[2] - line.frac))]
    tx = sum(d[0] for d in here) / len(here) + 4
    ty = sum(d[1] for d in here) / len(here) + y0
    s, now = _SPOT, time.monotonic()
    ease = 1.0 if s["x"] is None or now - s["last"] > 1 else 1 - math.exp(-(now - s["last"]) * 9)
    s["x"] = tx if s["x"] is None else s["x"] + (tx - s["x"]) * ease
    s["y"] += (ty - s["y"]) * ease
    s["last"] = now
    sx, sy, radius = s["x"], s["y"], max(16.0, min(22.0, bh * 0.4))

    top = 8  # the beam comes down from above
    for y in range(top, int(sy - radius), 3):
        spread = radius * (0.15 + 0.85 * (y - top) / max(1.0, sy - top))
        mid = c.cols + (sx - c.cols) * (y - top) / max(1.0, sy - top)
        for x in range(int(mid - spread), int(mid + spread), 4):
            if _rnd(x, y) > 0.55:
                c.dot(x, y, mix(0.5, 0.4))
    for y in range(int(sy - radius), int(sy + radius) + 1, 3):  # the pool of light
        for x in range(int(sx - radius), int(sx + radius) + 1, 3):
            d = math.hypot(x - sx, y - sy) / radius
            if d < 1:
                c.dot(x, y, mix(x / (c.cols * 2), 0.7 * (1 - d * d)))

    for x, y, o in dots:
        px, py = x + 4, y + y0
        d = math.hypot(px - sx, py - sy) / radius
        if d < 1:
            c.dot(px, py, _lerp_rgb(mix(px / (c.cols * 2)), WHITE, 1 - d))
        else:
            c.dot(px, py, mix(px / (c.cols * 2), 0.4) if o <= line.frac else (55, 56, 68))
    return bh // 8 + 1


# ---- dithered scenes --------------------------------------------------
# drawn in greys, then turned into dots; they keep clear of the lyrics
_SCENE = {}
_BAYER = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)


def _scene(c, name, paint, bands, fps=10):
    if not Image:
        return
    w, h = c.cols * 2, c.rows * 4
    key = (w, h, int(time.monotonic() * fps))
    s = _SCENE.setdefault(name, {"key": None, "dots": []})
    if s["key"] != key:
        im = Image.new("L", (w, h), 0)
        paint(im, edit.ImageDraw.Draw(im), w, h, bands)
        px = im.tobytes()
        # an ordered dither stays still from frame to frame, so it doesn't crawl
        s["key"], s["dots"] = key, [
            (i % w, i // w) for i, v in enumerate(px)
            if v and v > _BAYER[(i // w % 4) * 4 + i % w % 4] * 16 + 8]
    for x, y in s["dots"]:
        c.dot(x, y, mix(x / w, 0.7))


def _stars(d, w, h, count, seed):
    rng, t = random.Random(seed), time.monotonic()
    for i in range(count):
        x, y = rng.randrange(w), rng.randrange(max(1, h))
        if math.sin(t * 0.8 + i * 2.3) > -0.7:  # the odd twinkle
            d.point((x, y), fill=255)


def _crescent(d, x, y, r):
    d.ellipse((x, y, x + 2 * r, y + 2 * r), fill=255)
    d.ellipse((x + r * 0.7, y - r * 0.3, x + r * 2.7, y + r * 1.7), fill=0)


_PLANET = {}


def _paint_planetrise(im, d, w, h, bands):
    _stars(d, w, int(h * 0.75), w * h // 320, 4)
    top = int(h * 0.72)
    if _PLANET.get("size") != (w, h):
        r, cx = w * 0.68, w / 2
        cy = top + r
        land = Image.new("L", (w, h - top), 0)
        px = land.load()
        for y in range(h - top):
            for x in range(w):
                dx, dy = (x - cx) / r, (y + top - cy) / r
                q = dx * dx + dy * dy
                if q < 1:
                    rim = max(0, 1 - math.sqrt(1 - q) * 2.4)
                    bands_ = max(0, math.sin(dx * 9 + math.sin(dy * 23) * 2))
                    px[x, y] = int(min(255, 235 * rim + 45 * bands_))
        _PLANET.update(size=(w, h), land=land)
    glow = 0.75 + 0.6 * _loud("planetrise", sum(bands[:6]) / 6, 0.3)  # the rim swells
    im.paste(_PLANET["land"].point([min(255, int(v * glow)) for v in range(256)]), (0, top))
    _crescent(d, w * 0.82, h * 0.04, h * 0.07)


def _paint_moon_sea(im, d, w, h, bands):
    t = time.monotonic()
    low = _loud("moon sea", sum(bands[:6]) / 6, 0.3)
    _stars(d, w, int(h * 0.7), w * h // 420, 7)
    mx, r = w * 0.855, h * 0.085
    d.ellipse((mx - r, h * 0.03, mx + r, h * 0.03 + 2 * r), fill=255)
    horizon = int(h * 0.76)
    d.line((0, horizon, w, horizon), fill=255)
    rng = random.Random(2)
    for row, y in enumerate(range(horizon + 4, h, 3)):
        spread = (y - horizon + 2) * 0.9
        x = mx - spread
        while x < mx + spread:  # the moon's reflection, stirred by the bass
            n = rng.uniform(3, 10)
            sway = math.sin(t * 2 + row * 1.3 + x * 0.1) * (1 + 7 * low)
            d.line((x + sway, y, min(x + n, mx + spread) + sway, y), fill=255)
            x += n + rng.uniform(2, 5)
        for _ in range(w // 33):
            x = (rng.randrange(w) + t * (2 + row % 3) * (1 if row % 2 else -1)) % w
            d.line((x, y, x + 7, y), fill=130)


def _paint_ridges(im, d, w, h, bands):
    t = time.monotonic()
    loud = _loud("ridges", sum(bands) / len(bands), 0.15)
    _stars(d, w, int(h * 0.65), w * h // 360, 3)
    _crescent(d, w * 0.05, h * 0.03, h * 0.08)
    for k, (base, amp, shade) in enumerate(((0.79, 0.14, 75), (0.88, 0.10, 35), (0.95, 0.07, 0))):
        a = h * amp * (0.7 + 0.8 * loud)
        points = [(x, h * base + a * (0.6 * math.sin(x * 10 / w + k * 2 + t * 0.05 * (k + 1))
                                      + 0.4 * math.sin(x * 26 / w + k * 5 + t * 0.09 * (k + 1))))
                  for x in range(0, w + 4, 4)]
        d.polygon(points + [(w, h), (0, h)], fill=shade)
        d.line(points, fill=255)


@effect("planetrise")
def planetrise(c, bands):
    _scene(c, "planetrise", _paint_planetrise, bands)


@effect("moon sea")
def moon_sea(c, bands):
    _scene(c, "moon sea", _paint_moon_sea, bands)


@effect("ridges")
def ridges(c, bands):
    _scene(c, "ridges", _paint_ridges, bands)


# ---- 3D showcase effects --------------------------------------------

SINGULARITY = {"stars": [], "disk": [], "angle": 0.0, "last": None}


@effect("singularity")
def singularity(c, bands):
    """3D Gargantua-style black hole with Doppler-beamed accretion disk & lensed halo."""
    now = time.monotonic()
    dt = 0.0 if SINGULARITY["last"] is None else min(0.05, now - SINGULARITY["last"])
    SINGULARITY["last"] = now

    w, h = c.cols * 2, c.rows * 4
    cx, cy = w / 2, h / 2

    avg = sum(bands) / len(bands) if bands else 0.0
    low = sum(bands[:max(1, len(bands) // 5)]) / max(1, len(bands) // 5) if bands else 0.0

    if not SINGULARITY["stars"]:
        rng = random.Random(42)
        for _ in range(130):
            SINGULARITY["stars"].append((
                rng.uniform(0, math.tau),
                rng.uniform(0.35, 1.35),
                rng.uniform(0, math.tau),
            ))

    if not SINGULARITY["disk"]:
        rng = random.Random(99)
        for _ in range(2100):
            u = rng.random() ** 1.55
            r = 1.06 + u * 2.15
            theta = rng.uniform(0, math.tau)
            y_off = rng.gauss(0.0, 0.022 + 0.04 * u)
            SINGULARITY["disk"].append((r, theta, y_off, u, 1.0 / (r ** 1.25)))

    SINGULARITY["angle"] += dt * (0.65 + avg * 1.4 + low * 1.2)
    rot = SINGULARITY["angle"]

    unit = min(w, h) * 0.215
    eh_r = unit * (0.98 + low * 0.07)
    photon_r = eh_r * 1.03
    tilt = 0.19
    roll = -0.16
    cos_r, sin_r = math.cos(roll), math.sin(roll)

    c_hot = (255, 250, 232)
    c_gold = (255, 198, 92)
    c_amber = (242, 108, 32)
    c_crimson = (145, 26, 22)
    c_star = (175, 212, 255)

    def place_rolled(dx, dy):
        return int(cx + dx * cos_r - dy * sin_r), int(cy + dx * sin_r + dy * cos_r)

    def disk_color(u, doppler, band_val, brightness):
        beam = max(0.28, min(1.38, 0.78 + doppler * 0.52))
        heat = max(0.0, min(1.0, (1.0 - u) * 0.76 + doppler * 0.26 + band_val * 0.30))
        if heat > 0.66:
            col = _lerp_rgb(c_gold, c_hot, (heat - 0.66) / 0.34)
        elif heat > 0.32:
            col = _lerp_rgb(c_amber, c_gold, (heat - 0.32) / 0.34)
        else:
            col = _lerp_rgb(c_crimson, c_amber, heat / 0.32)
        glow = max(0.14, min(1.0, brightness * beam * (0.62 + avg * 0.52)))
        return (int(col[0] * glow), int(col[1] * glow), int(col[2] * glow))

    for ang, dist, twinkle in SINGULARITY["stars"]:
        base_r = dist * min(w, h) * 0.58
        lens_r = math.sqrt(base_r * base_r + (eh_r * 1.18) ** 2)
        if lens_r < eh_r * 1.24:
            continue
        sx = int(cx + math.cos(ang) * lens_r)
        sy = int(cy + math.sin(ang) * lens_r)
        if 0 <= sx < w and 0 <= sy < h:
            g = 0.26 + 0.38 * (0.5 + 0.5 * math.sin(now * 1.8 + twinkle))
            c.dot(sx, sy, (int(c_star[0] * g), int(c_star[1] * g), int(c_star[2] * g)))

    back_pts, front_pts = [], []
    for r, theta0, y_off, u, speed in SINGULARITY["disk"]:
        a = theta0 + rot * speed
        band_val = level(bands, u)
        spiral = math.sin(r * 6.5 - a * 2.0 + now * 2.4) * 0.03
        x3 = r * math.cos(a)
        z3 = r * math.sin(a)
        y3 = y_off + spiral * (0.5 + band_val * 1.2)
        doppler = -x3 / max(0.01, r)

        if z3 > 0:
            phi = math.acos(max(-1.0, min(1.0, x3 / r)))
            arch_r = eh_r * (1.03 + u * (0.72 + band_val * 0.22))
            lx = math.cos(phi) * arch_r
            tx, ty = place_rolled(lx, -math.sin(phi) * arch_r * (0.94 + 0.06 * (1.0 - u)))
            back_pts.append((tx, ty, disk_color(u, doppler * 0.9, band_val, 1.0 - u * 0.52)))
            if u < 0.72:
                bx, by = place_rolled(lx, math.sin(phi) * arch_r * (0.86 + 0.04 * (1.0 - u)))
                back_pts.append((bx, by, disk_color(u, doppler * 0.78, band_val, 0.78 - u * 0.5)))

        dx = x3 * unit
        dy = (z3 * tilt - y3) * unit
        if z3 > 0 and math.hypot(dx, dy) < eh_r * 1.02:
            continue
        sx, sy = place_rolled(dx, dy)
        col = disk_color(u, doppler, band_val, 1.08 - u * 0.44)
        (back_pts if z3 > 0 else front_pts).append((sx, sy, col))

    for x, y, col in back_pts:
        if 0 <= x < w and 0 <= y < h:
            c.dot(x, y, col)

    ring_steps = int(eh_r * 10)
    for i in range(ring_steps):
        ang = (i / ring_steps) * math.tau
        doppler = -math.cos(ang)
        pulse = 1.0 + 0.012 * math.sin(ang * 3.0 + now * 4.0) + low * 0.025
        sx, sy = place_rolled(math.cos(ang) * photon_r * pulse, math.sin(ang) * photon_r * pulse)
        if 0 <= sx < w and 0 <= sy < h:
            c.dot(sx, sy, _lerp_rgb(c_amber, c_hot, 0.62 + doppler * 0.34, min(1.0, 0.88 + low * 0.3)))

    for x, y, col in front_pts:
        if 0 <= x < w and 0 <= y < h:
            c.dot(x, y, col)


GALAXY = {"pts": [], "angle": 0.0, "last": None}


@effect("galaxy")
def galaxy(c, bands):
    """Tilted 3D logarithmic spiral galaxy with incandescent core and blue-violet arms."""
    now = time.monotonic()
    dt = 0.0 if GALAXY["last"] is None else min(0.05, now - GALAXY["last"])
    GALAXY["last"] = now

    w, h = c.cols * 2, c.rows * 4
    cx, cy = w / 2, h / 2

    avg = sum(bands) / len(bands) if bands else 0.0
    low = sum(bands[:max(1, len(bands) // 5)]) / max(1, len(bands) // 5) if bands else 0.0

    pts = GALAXY["pts"]
    if not pts:
        rng = random.Random(2026)
        arms = 4
        for i in range(2300):
            if i < 420:
                r = rng.random() ** 1.8 * 0.24
                theta = rng.uniform(0, math.tau)
                y = rng.gauss(0.0, 0.065 * (1.0 - r * 2.0))
                kind = 0
            elif i < 2080:
                arm = i % arms
                u = rng.random() ** 1.1
                r = 0.14 + u * 0.96
                spin = r * 4.4
                spread = (0.14 + u * 0.28) * rng.gauss(0.0, 0.55)
                theta = (arm / arms) * math.tau + spin + spread
                y = rng.gauss(0.0, 0.032 * (1.0 - u * 0.55))
                kind = 1
            else:
                r = rng.uniform(0.35, 1.18)
                theta = rng.uniform(0, math.tau)
                y = rng.gauss(0.0, 0.18)
                kind = 2
            pts.append((r, theta, y, kind, rng.uniform(0, math.tau)))

    GALAXY["angle"] += dt * (0.24 + avg * 0.45)
    rot = GALAXY["angle"]
    scale = min(w, h) * (0.62 + low * 0.06)
    tilt = 0.42
    roll = -0.22
    cr, sr = math.cos(roll), math.sin(roll)
    dist = 3.2

    c_core = (255, 248, 225)
    c_gold = (255, 188, 105)
    c_blue = (95, 168, 255)
    c_violet = (155, 92, 245)

    for r, theta0, y0, kind, phase in pts:
        a = theta0 + rot * (1.0 / (0.35 + r * 0.85))
        u = max(0.0, min(1.0, r / 1.1))
        band_val = level(bands, u)
        x3 = r * math.cos(a)
        z3 = r * math.sin(a)
        y3 = y0 + math.sin(r * 10.0 - now * 2.2) * band_val * 0.045

        p = dist / (dist + z3 + 0.8)
        dx = x3 * scale * p
        dy = (z3 * tilt - y3) * scale * p
        sx = int(cx + dx * cr - dy * sr)
        sy = int(cy + dx * sr + dy * cr)
        if not (0 <= sx < w and 0 <= sy < h):
            continue

        if kind == 0:
            glow = min(1.0, (0.78 + low * 0.35) * (1.0 - r * 1.4))
            col = _lerp_rgb(c_gold, c_core, max(0.0, 1.0 - r * 4.5), glow)
        elif kind == 1:
            twinkle = 0.82 + 0.18 * math.sin(now * 3.0 + phase)
            glow = max(0.18, min(1.0, (1.05 - u * 0.52) * twinkle * (0.65 + avg * 0.45 + band_val * 0.25)))
            if u < 0.38:
                col = _lerp_rgb(c_gold, c_core, 1.0 - u / 0.38, glow)
            elif u < 0.72:
                col = _lerp_rgb(c_gold, c_blue, (u - 0.38) / 0.34, glow)
            else:
                col = _lerp_rgb(c_blue, c_violet, (u - 0.72) / 0.28, glow)
        else:
            glow = 0.22 + 0.22 * (0.5 + 0.5 * math.sin(now * 2.0 + phase))
            col = (int(175 * glow), int(205 * glow), int(255 * glow))

        c.dot(sx, sy, col)


HOPF = {"ax": 1.05, "ay": 0.45, "phase": 0.0, "last": None}


@effect("hopf")
def hopf(c, bands):
    """4D-to-3D stereographic Hopf fibration of linked braided Villarceau circles."""
    now = time.monotonic()
    dt = 0.0 if HOPF["last"] is None else min(0.05, now - HOPF["last"])
    HOPF["last"] = now

    w, h = c.cols * 2, c.rows * 4
    cx, cy = w / 2, h / 2

    avg = sum(bands) / len(bands) if bands else 0.0
    low = sum(bands[:max(1, len(bands) // 5)]) / max(1, len(bands) // 5) if bands else 0.0

    HOPF["ay"] += dt * (0.38 + avg * 0.85)
    ax = HOPF["ax"] + 0.18 * math.sin(now * 0.4)
    HOPF["phase"] += dt * (0.65 + low * 1.1)

    say, cay = math.sin(HOPF["ay"]), math.cos(HOPF["ay"])
    sax, cax = math.sin(ax), math.cos(ax)
    scale = min(w, h) * (0.29 + low * 0.05)
    dist = 4.4

    layers = (
        (0.72, 10, (255, 200, 85)),
        (1.18, 12, (60, 240, 255)),
    )
    segs = 72

    for li, (eta, n_fibers, base_col) in enumerate(layers):
        band_val = level(bands, li * 0.5)
        ce = math.cos(eta * 0.5)
        se = math.sin(eta * 0.5)
        for fi in range(n_fibers):
            phi = (fi / n_fibers) * math.tau + HOPF["phase"] * (0.25 if li % 2 == 0 else -0.20)
            col_fiber = _hsv_rgb((fi / n_fibers) * 0.9 + li * 0.18 + now * 0.06, 0.85, 1.0)
            tint = _lerp_rgb(base_col, col_fiber, 0.65)
            prev = None
            for si in range(segs + 1):
                xi = (si / segs) * math.tau
                x1 = ce * math.cos(xi)
                x2 = ce * math.sin(xi)
                x3 = se * math.cos(phi + xi)
                x4 = se * math.sin(phi + xi)

                denom = max(0.42, 1.0 - x4 * 0.62)
                x, y, z = x1 / denom, x2 / denom, x3 / denom
                pulse = 1.0 + band_val * 0.10
                x, y, z = x * pulse, y * pulse, z * pulse

                tx, tz = x * cay + z * say, -x * say + z * cay
                ty, tz = y * cax - tz * sax, y * sax + tz * cax

                p = dist / (dist + tz + 1.0)
                sx = int(cx + tx * scale * p)
                sy = int(cy + ty * scale * p)
                if 0 <= sx < w and 0 <= sy < h:
                    depth = max(0.28, min(1.0, 1.0 - (tz + 2.1) / 4.2))
                    glow = min(1.0, depth * (0.78 + avg * 0.42))
                    col = (int(tint[0] * glow), int(tint[1] * glow), int(tint[2] * glow))
                    c.dot(sx, sy, col)
                    if prev is not None and abs(sx - prev[0]) + abs(sy - prev[1]) <= 8:
                        mx, my = (sx + prev[0]) // 2, (sy + prev[1]) // 2
                        c.dot(mx, my, col)
                prev = (sx, sy)


DIPOLE = {"rot": 0.28, "last": None}


@effect("dipole")
def dipole(c, bands):
    """3D magnetic dipole field lines arching around a glowing pulsar sphere."""
    now = time.monotonic()
    dt = 0.0 if DIPOLE["last"] is None else min(0.05, now - DIPOLE["last"])
    DIPOLE["last"] = now

    w, h = c.cols * 2, c.rows * 4
    cx, cy = w / 2, h / 2

    avg = sum(bands) / len(bands) if bands else 0.0
    low = sum(bands[:max(1, len(bands) // 5)]) / max(1, len(bands) // 5) if bands else 0.0
    DIPOLE["rot"] += dt * (0.38 + avg * 0.85)

    scale = min(w, h) * (0.24 + low * 0.03)
    tilt = 0.22
    ct, st = math.cos(tilt), math.sin(tilt)
    roll = -0.32
    cr, sr = math.cos(roll), math.sin(roll)
    dist = 5.0

    def project(x, y, z):
        ry_x = x * math.cos(DIPOLE["rot"]) + z * math.sin(DIPOLE["rot"])
        ry_z = -x * math.sin(DIPOLE["rot"]) + z * math.cos(DIPOLE["rot"])
        tx, ty, tz = ry_x, y * ct - ry_z * st, y * st + ry_z * ct
        rx = tx * cr - ty * sr
        ry = tx * sr + ty * cr
        p = dist / (dist + tz + 1.0)
        return int(cx + rx * scale * p), int(cy + ry * scale * p), tz

    c_field = (75, 175, 255)
    c_aurora = (85, 255, 195)
    c_pulse = (255, 248, 220)
    c_core = (210, 232, 255)

    sphere_r = 0.42
    for lat_i in range(-2, 3):
        lat = lat_i * 0.42
        rr = sphere_r * math.cos(lat)
        yy = sphere_r * math.sin(lat)
        for s in range(36):
            a = (s / 36) * math.tau
            sx, sy, sz = project(rr * math.cos(a), yy, rr * math.sin(a))
            if 0 <= sx < w and 0 <= sy < h:
                depth = max(0.38, min(1.0, 1.0 - (sz + 1.0) / 2.2))
                c.dot(sx, sy, (int(c_core[0] * depth), int(c_core[1] * depth), int(c_core[2] * depth)))

    shells = ((1.45, 8), (2.25, 10))
    for si, (L, n_az) in enumerate(shells):
        band_val = level(bands, si * 0.45 + 0.15)
        L_live = L * (1.0 + band_val * 0.12 + low * 0.08)
        for fi in range(n_az):
            phi = (fi / n_az) * math.tau
            cphi, sphi = math.cos(phi), math.sin(phi)
            steps = 76
            for k in range(steps + 1):
                u = k / steps
                theta = 0.16 + u * (math.pi - 0.32)
                st_h, ct_h = math.sin(theta), math.cos(theta)
                r = L_live * st_h * st_h
                if r < sphere_r * 0.95:
                    continue
                sx, sy, sz = project(r * st_h * cphi, r * ct_h, r * st_h * sphi)
                if 0 <= sx < w and 0 <= sy < h:
                    depth = max(0.28, min(1.0, 1.0 - (sz + 2.4) / 4.8))
                    polar = max(0.0, abs(ct_h) - 0.45) / 0.55
                    base = _lerp_rgb(c_field, c_aurora, polar * 0.9)
                    wave = math.sin(u * 14.0 - now * (4.2 + si * 1.4) + fi * 1.7)
                    if wave > 0.72:
                        col = _lerp_rgb(base, c_pulse, (wave - 0.72) / 0.28, min(1.0, depth * 1.15))
                    else:
                        glow = depth * (0.58 + avg * 0.38)
                        col = (int(base[0] * glow), int(base[1] * glow), int(base[2] * glow))
                    c.dot(sx, sy, col)
