<p align="center"><img src="logo.svg" alt="lahar" width="600"></p>

# lahar

A lyrics visualiser for your terminal: synced lyrics in large Braille lettering, a spectrum, and colours taken from the song's cover. Inspired by [brume](https://github.com/PzN2s/brume).

## Requirements

Linux, Python 3.8+, and a truecolor terminal with a Braille-capable font (written with kitty in mind). Around 100x32 cells looks best.

| Package | Needed for |
| --- | --- |
| `mpv`, `yt-dlp` | searching and playing songs |
| `playerctl` | following other players (MPRIS) |
| `python-pillow` | large lettering and cover colours (optional) |
| `ffmpeg` | background video (optional) |
| `cava` | spectrum that reacts to real audio (optional) |

On Arch based systems:

```
sudo pacman -S mpv yt-dlp playerctl python-pillow libraqm harfbuzz fribidi noto-fonts cava
```

## Install

First install the dependencies for your distro.

Arch, CachyOS, Manjaro:

```
sudo pacman -S --needed git python mpv yt-dlp playerctl python-pillow libraqm noto-fonts ffmpeg cava
```

Debian, Ubuntu, Mint:

```
sudo apt update
sudo apt install git python3 mpv yt-dlp playerctl python3-pil fonts-noto ffmpeg cava
```

Fedora:

```
sudo dnf install git python3 mpv yt-dlp playerctl python3-pillow google-noto-sans-fonts ffmpeg-free cava
```

openSUSE Tumbleweed:

```
sudo zypper install git python3 mpv yt-dlp playerctl python3-Pillow noto-sans-fonts ffmpeg cava
```

Void:

```
sudo xbps-install -S git python3 mpv yt-dlp playerctl python3-Pillow noto-fonts-ttf ffmpeg cava
```

Then, on any distro:

```
git clone https://github.com/sarangt123/lahar.git ~/.local/share/lahar-app
mkdir -p ~/.local/bin
chmod +x ~/.local/share/lahar-app/lahar.py
ln -sf ~/.local/share/lahar-app/lahar.py ~/.local/bin/lahar
lahar
```

Your settings, playlists and history are kept in the same folder.

To update:

```
git -C ~/.local/share/lahar-app pull
```

If `lahar` is not found, add `~/.local/bin` to your `PATH`. The `yt-dlp` in Debian and Ubuntu is often too old for YouTube. If playback fails, remove it with `sudo apt remove yt-dlp`, then run `sudo apt install pipx` and `pipx install "yt-dlp[default]"`.

## Usage

```
lahar                      # follow whatever is playing
lahar artist song name   # search YouTube, play, show lyrics
lahar ~/Music            # play your own files (a folder or files)
```

| Key | Action |
| --- | --- |
| `/` | search and play a song |
| `a` | search and add a song to the queue |
| `f` | search and choose from the results |
| `o` | play your own file or folder |
| `n` | play the next queued song |
| `r` | play the previous song |
| `9`, `0` | volume down, up |
| `?` | list all keys |
| `d` | download the current song (or highlighted search result) to `~/Music/lahar` |
| `+` | add the current song to a playlist |
| `u` | show the queue |
| `p` | show playlists |
| `i` | show your taste profile |
| `space` | pause or resume |
| left, right | seek 5 seconds |
| `[`, `]` | shift lyric timing by 0.25 s (remembered per song) |
| `t` | next text style |
| `b` | next bar style |
| `v` | lyrics, circle or nothing in the centre |
| `m` | switch between simple and full view |
| `e` | next edit preset, or off |
| `,` | settings menu (up/down to move, left/right to change, esc to close) |
| `s` | stop playback started by lahar |
| `q` | quit |

## Downloads

Press `d` to save a song to `~/Music/lahar`. The first time in each run, lahar shows a notice and asks you to type `I ACCEPT` to confirm that you have the right to save what you download and are responsible for how you use it. Saved songs are marked `✓` in lists and play from the file. Lyrics are kept once they have been shown, so a song you have already played with lyrics still has them offline.

## Your own music

Press `o` and type or drag in a file or folder, or pass it on the command line. This needs only `mpv`, not `yt-dlp`. Lyrics are looked up online using the file's artist and title tags, or its file name.

## Simple mode

Press `m`, start with `lahar --simple` (or `-s`), or turn on "Simple mode" in settings. It shows the title, the lyrics in ordinary text and the time, with no spectrum, effects, backgrounds or album art.

## Styles

Text: `yatra` (default), `plain`, `big`, `wave`, `outline`, `typewriter`, `build`, `caps`, `bounce`, `mass`, `phonk`, `feel good`, `romance`

Bars: `silk`, `bars`, `dots`, `rain`, `peaks`, `ribbon`, `off`, `skyline`

Your last choice is remembered. You can also pick with flags:

```
lahar -t wave -b peaks
```

## Writing your own

Add them to `styles.py` in this folder and restart lahar. `caps`, `bounce` and `skyline` are there as examples.

A style is a decorated function.

**`@text_style("name")`** receives `(c, line)` and returns how many rows it used above and below the centre.

| Field | Meaning |
| --- | --- |
| `line.text` | the current lyric line |
| `line.frac` | sweep progress, 0 to 1 |
| `line.age` | seconds since the line started |
| `line.mid` | centre row |
| `line.height` | rows in the lyric area |

**`@bar_style("name")`** receives `(c, bands, mid)`: 32 values from 0 to 1 and the row to draw around.

| Helper | Does |
| --- | --- |
| `c.cols`, `c.rows` | window size in cells |
| `c.dot(x, y, rgb)` | one Braille dot (2 per column, 4 per row) |
| `c.text(row, string, rgb)` | centred text |
| `mix(u, k=1.0)` | colour at `u` in the gradient, `k` sets brightness |
| `level(bands, u)` | band value at `u` |
| `big_style(c, line, move, paint)` | large lettering; `move(x, y)` returns a new y, `paint(dots, frac)` filters dots |

A style that crashes shows its error on the top line and the default takes over. `styles.py` is ordinary Python with full access to your account, so read other people's files before using them.

## Troubleshooting

* **Small text:** enlarge the window or install `python-pillow`.
* **Wave ignores the music:** install `cava`. Without it the motion is canned.
* **Lyrics early or late:** nudge with `[` and `]`.
* **No lyrics:** they come from [LRCLIB](https://lrclib.net), which may not have the track.
* **No cover colours:** your own files don't show cover art yet.
* **Broken Indic or RTL lyrics (detached letters or `□` boxes):** Pillow needs `libraqm` (HarfBuzz + FriBidi) for complex script shaping, plus modern fonts covering the script (e.g. `noto-fonts`). Check with `python3 -c "from PIL import features; print(features.check('raqm'))"` — if it prints `False` (common with `pip` wheels), install your distro's `python-pillow` alongside `libraqm`, `harfbuzz`, `fribidi` and `noto-fonts`. If `raqm` is `True` and Indic conjuncts or chillus still break, check which font is matched with `fc-match -f "%{file}\n" "sans:bold:charset=0d2e"`: legacy packs like `ttf-indic-otf` lack modern shaping tables and can override `noto-fonts` (remove with `sudo pacman -Rns ttf-indic-otf && fc-cache -fv`).

## Themes

Pick one in the settings menu (`,`) or with `--theme`. `cover` (default) follows the album art, `terminal` uses your terminal's colours, and `lahar`, `mocha`, `gruvbox`, `nord`, `tokyo` and `mono` are fixed. Add your own in `styles.py`:

```
theme("sunset", [(255, 95, 109), (255, 195, 113), (162, 102, 180)])
```

## Background pictures

Use your own images. Add them with

```
lahar --add-picture ~/Pictures/beach.jpg
```

or copy `.jpg`, `.png` or `.webp` files into `backgrounds/` (1920x1200 works well). Then open settings (`,`), set "Background image" to `pictures`, and pick one under "Picture", or `per song` to give each song its own. This needs `python-pillow` and looks best in kitty.

## Edit mode

Off by default. Press `e` to step through the presets, start with `lahar --edit mass` (or `-e "feel good"`), or choose one under "Edit mode" in settings. A preset replaces the lyric style, effect, spectrum and background, and your own choices come back when you turn it off.

| Preset | Lyric style | Effect | Background |
| --- | --- | --- | --- |
| `mass` | huge gold slams | `embers` | orange and red, hits hard |
| `phonk` | torn, split colours | `neon grid` | purple, scan lines |
| `feel good` | bouncing words | `confetti` | warm and bright |
| `romance` | italic serif, written on | `hearts` | soft pink, slow |

Each part also works by itself: the lyric styles, effects and backgrounds are ordinary choices in settings. To add a preset, see `PRESETS` in `edit.py`.

Word timing is estimated, so it can be slightly off. Big lettering and pictures need `python-pillow`, the bass reaction needs `cava`, and it looks best in kitty. `mass` and `phonk` have fast movement and shaking.

## Centre view

Press `v`, or change "Centre" in settings:

* `lyrics`: synced lyrics (the default)
* `circle`: a round visualizer with the album art in the middle
* `nothing`: leaves the middle empty

The album art needs `python-pillow`. To clear the screen further, turn off the spectrum, effect, progress bar and key hints in settings.

## Queue and playlists

Queued songs play one after another. While one plays, the next is downloaded to a temporary folder along with its lyrics, then deleted after use. Turn off "Preload next song" in settings to save data. The queue is kept when you quit; press `n` next time to carry on (`c` in the queue view clears it). Press `w` in the queue view to save it as a playlist.

A playlist is a text file in `playlists/` with one `Artist - Title` per line.

In the playlists view (`p`), `n` makes a playlist, `r` renames it, `x` twice deletes it and `o` opens it. Inside one, `a` adds a song, `d` removes it, `J`/`K` move it, `e` queues it and `+` copies it to another playlist.

To import from Spotify, export the playlist as CSV with [Exportify](https://exportify.app/), then press `p`, `i` and enter the file's path, or run:

```
lahar --import ~/Downloads/my_playlist.csv
lahar --playlist my_playlist
```

## Getting the right version

lahar checks the top five YouTube results and prefers plain audio uploads over music videos, live versions and remixes (unless you ask for one). Playlists imported from Spotify keep each song's length, shown as `[3:45]`, and the closest upload wins. If no synced lyrics fit the length, lahar uses the video's own captions when someone has uploaded them.

## Background video

Turn on "Background video" in settings. `same upload` shows the video of what you are hearing; plain audio uploads only have a still cover there. `music video` searches for the music video instead, which may not line up with the audio. kitty shows a full image behind the text; other terminals show coloured cells. It uses extra data and CPU.

## DJ mode

Off by default; turn on "DJ mode" in settings (`,`). At a song's most intense parts, lahar adds fireworks, streaks, a glowing frame and taller bars. For files on your computer it reads the audio first (needs `ffmpeg`), so the effects land on time. For streams and other players it reacts as the music gets louder, which needs `cava`. Leave it off if you'd rather not have fast movement.

## Effects and background image

"Effect" in settings picks what drifts behind the text: motes, rain, snow, stars, fireflies, bubbles, ripples or off. "Background image" set to `album art` shows the current cover, blurred and darkened ("Background brightness" adjusts it). It needs Pillow; without it you get a plain dark colour. Set it to `generative` for art painted by the music: each hit blooms a soft shape, low notes on the left and high notes on the right, in the theme's colours. It needs `cava` to hear the song. Background video covers it when it is playing.

## Lyrics provider

"Lyrics from" in settings picks `auto` (default: tries LRCLIB and the video's captions), `lrclib`, `netease` (unofficial, may stop working, and only used if you choose it) or the video's `captions`. Changing it reloads the current song's lyrics.

## Autoplay

Turn on "Autoplay new songs" in settings. When nothing is queued, lahar looks at the YouTube Mix of up to three recent songs (your own picks first), and its own small model chooses one. The message that announces the song says why.

The model learns from the autoplay songs you finish or skip. It remembers which artists you finish, lets old plays count less over time, avoids recent songs and artists, and now and then takes a chance on something else. If the Mix can't be reached, it replays songs you finished before.

## Your taste

Everything lahar plays is recorded in `taste.db` in this folder, even with autoplay off. Other players it follows are not recorded. The file stays on your computer; YouTube only sees the searches and Mix requests made through `yt-dlp`.

Press `i` to see what it knows. Left and right switch between the three pages.

| Page | Shows | Keys |
| --- | --- | --- |
| your taste | traits (after 20 plays), why this song, model weights | `P` pause learning, `w` export, `R` twice erases all |
| artists | plays and skips per artist | `m` more, `v` less (again to undo), `x` twice forgets |
| history | every recorded play | `x` twice forgets the song |

A skip means you moved on within the first 30 seconds. A song counts as finished at 80%. Stopping or quitting part way is not counted against it.

## Legal

lahar is not affiliated with or endorsed by YouTube, Google, NetEase or LRCLIB. Songs, lyrics, artwork and videos belong to their owners. You are responsible for following the terms of the services you use and the copyright law where you live. Only download content you own, that is openly licensed, or that you have permission to save. The software comes with no warranty; see [LICENSE](LICENSE).
