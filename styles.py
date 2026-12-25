# Your lahar styles. Keep this file beside lahar.py.
# No imports needed. Names must not clash with built-in ones.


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
