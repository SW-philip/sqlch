# sqlch

**sqlch** plays internet radio, podcasts, YouTube, Spotify, Jellyfin, and
your local music and video on the Linux desktop, all from one background
daemon. It has three frontends: a **CLI**, a **Textual TUI**, and
**sqlch-gui**, a GTK4 Wayland app with a separate window per pane. It is
packaged for NixOS and also runs as a plain Python application.

The look and the window model come from **Winamp**: a compact player, and a
small window for each source that you can place wherever you like. Snapping
and docking are left to the compositor (Pinnacle's snap groups, for example).

Radio is still the core: live streams, a rolling timeshift buffer of up to
an hour, lossless recording, and metadata enrichment. Everything else plugs
in as a *source*.

---

## Screenshots

**sqlch-gui**: the player with the Radio, Podcasts, Visualizer, and Playlist windows open.

![sqlch-gui: the player next to its Radio, Podcasts, Visualizer and Playlist windows](assets/sqlch-gui.png)

**sqlch tui**: searching RadioBrowser while a station plays.

![The sqlch TUI: transport and library on the left, RadioBrowser search results on the right](assets/sqlch-tui.png)

---

## What sqlch is

- A **multi-source player** — each source is a small module with search, browse, and resolve; the GUI gives every source its own pane
- A **daemon + IPC** architecture — a long-running process owns playback state; the CLI, TUI, and GUI all talk to it over a Unix socket (the CLI and TUI can also play radio without it)
- A **local station library** — stations are saved with tags, groups and favorites (the last two in the GUI), a play count and when they were last played
- A **GTK4 app** (`sqlch-gui`) — a Now Playing window plus one window per pane, themed live from a palette file
- **Radio timeshift** — seek back through a live stream, up to an hour (less above roughly 350 kbps, where the 160 MB buffer fills first)
- A **queue** — drag stations and tracks from any source into the Playlist pane (or use *Add to queue* / *Play next* in a row's menu); finished items advance to the next entry or the next item in the list you started from, and a RADIO / MEDIA toggle decides what next/prev and your media keys walk
- **Gapless playback** — the next local, Jellyfin, or podcast track is handed to mpv before the current one ends; ReplayGain tags are honoured (album gain, else track), and untagged audio and radio are turned down 10 dB to match
- **Station curation** — a station added from a search is sampled for two weeks (four if that wasn't enough to tell); if somebody clearly programs it and it plays things you haven't heard, it becomes a preset
- A **visualizer** — bars, mirrored bars, waveform, radial, Winamp-style classic and scope modes in their own window, with maximize and fullscreen
- **Stream recording** — bit-perfect capture of the raw stream via mpv, remuxed losslessly (no re-encode) into a tagged file per station
- **Favorites, follows, and watch progress** — star anything, follow podcasts and YouTube channels (new YouTube uploads arrive as in-app toasts), and resume videos where you left off
- An **MPRIS2 player** — integrates with desktop environments via D-Bus (playerctl, waybar, etc.)
- A **metadata enricher** — ICY stream titles are enriched via Spotify and MusicBrainz in the background; cover art comes from Spotify
- **Packaged with Nix** — the CLI builds cleanly as a flake package; the GUI ships as a home-manager module

### Sources

| Source | What it does | Setup |
|---|---|---|
| **Radio** | Library plus RadioBrowser discovery, live ICY track info, timeshift, recording | none |
| **Podcasts** | Apple Podcasts and Podcast Index search, RSS episodes, follow shows | optional Podcast Index key |
| **YouTube** | Search, channel/playlist shortcuts, follow channels, played through mpv's yt-dlp hook | `yt-dlp` |
| **Spotify** | Catalog search, your playlists and followed artists; playback handed to go-librespot or the desktop app | Accounts pane, or `SPOTIFY_CLIENT_ID`/`SECRET` and `sqlch spotify-login` |
| **Jellyfin** | Browse and search your server's libraries and playlists, direct-file playback | Accounts pane, or `sources.jellyfin.server` and an API key file |
| **Local Library** | Browse and search a folder of music by file and folder name | `~/Music`, or `sources.local.library_root` |
| **Local Video** | Browse and search a folder of video; plays in its own mpv window | `~/Videos`, or `sources.video.library_root` |

Sources are configured under a `sources` table in
`~/.config/sqlch/sqlch.json`. A source that isn't set up shows a one-line
hint in its pane instead of an empty list. Keys can be entered in
the GUI (Sources > Accounts; kept in `~/.local/share/sqlch/accounts.json`, mode
0600), set in the environment (Spotify and Podcast Index), or read from files
(by default under `/run/secrets`). They are never stored in the config.

The Accounts pane also picks which sources the menu lists. To leave some out of
an install altogether, name the ones to keep in the home-manager option
`sqlch.gui.sources` (or `SQLCH_SOURCES`):

```nix
sqlch.gui.sources = [ "local" "youtube" "podcasts" ];
```

---

## What sqlch is not

- Not a Spotify *player* — Spotify audio is played by go-librespot or the Spotify desktop app; sqlch browses, searches, and drives it
- Not a library manager — it doesn't tag, transcode, or organize your files
- Not dependent on global Python state or system packages for the CLI/TUI/daemon, when built with Nix

---

## Architecture

```
sqlch/
├── cli/
│   └── main.py          # Argument parsing and command dispatch
├── core/       # Playback, IPC, library, enrichment, discovery
│   ├── paths.py         # XDG directories, atomic file writes
│   ├── config.py        # Reads sqlch.json
│   ├── player.py        # mpv lifecycle, IPC helpers, metadata watcher
│   ├── daemon.py        # Unix socket server, command handler
│   ├── client.py        # Client side of daemon IPC
│   ├── library.py       # Station CRUD, play tracking
│   ├── recorder.py      # Stream recording session + lossless remux
│   ├── mpris_daemon.py  # MPRIS2 D-Bus publisher
│   ├── enrich.py        # Track enrichment + cache: Spotify, then MusicBrainz
│   ├── spoti.py         # The Spotify half of enrichment
│   ├── tracks.py        # ICY title splitting, enrichment cache key
│   ├── discover.py      # RadioBrowser search
│   ├── follows.py       # Favorites, followed channels and podcasts
│   ├── watcher.py       # Polls followed channels, queues new-upload notices
│   ├── progress.py      # Watch/listen progress for resume
│   ├── handoff.py       # Playback delegated to go-librespot / Spotify desktop
│   ├── playqueue.py     # Persistent queue: entries, mode, resume point
│   ├── transport.py     # Advance, next/prev, radio/media mode, parking
│   ├── accounts.py      # Keys entered in the GUI, and checking them
│   ├── spotify_auth.py  # Spotify user login (PKCE) and token refresh
│   ├── icyprobe.py      # Fetches a station's ICY StreamTitle without starting playback
│   ├── curation.py      # Probation for new stations, and who makes the presets
│   ├── curation_db.py   # SQLite store behind curation.py
│   ├── awake.py         # Keeps the screen on while a video plays
│   ├── urlcheck.py      # Which URLs may reach a player
│   └── notify.py        # Desktop notifications
├── sources/    # Pluggable media sources, one module each
│   ├── base.py          # Item and Target types
│   ├── _files.py        # Folder browsing shared by local and video
│   ├── _podcast_dirs.py # Podcast directory clients
│   ├── podcasts.py      # Apple Podcasts + Podcast Index, RSS episodes
│   ├── youtube.py       # yt-dlp search, shortcuts, follows
│   ├── spotify.py       # Catalog, playlists, followed artists
│   ├── jellyfin.py      # Jellyfin libraries and search
│   ├── local.py         # Local music folder
│   └── video.py         # Local video folder
└── tui/        # Textual-based interface (optional)

sqlch_gui/      # GTK4 app, same daemon
├── __main__.py          # Gtk.Application entry point
├── daemon.py            # IPC client (mirrors sqlch.core.client)
├── palette.py           # Loads palette.sh into a color dict for theming
├── metadata.py          # Track metadata + cover art for the Now Playing card
├── library.py           # Station edits, groups, favorites, frequencies
├── radiobrowser.py      # RadioBrowser lookups for Discover
├── fleet.py             # Playback on other hosts, via sqlch-http-bridge
├── audio_tap.py         # Audio samples for the visualizer
└── ui/
    ├── window.py         # Player window and daemon loop
    ├── now_playing.py    # Now Playing card: cover art, controls, volume
    ├── header.py         # Its top: nameplate, track and station, tabs
    ├── station_list.py   # Library panel: favorites, search, station rows
    ├── radio_pane.py     # Radio pane with Library and Discover pills
    ├── source_pane.py    # The pane for any registered source
    ├── accounts_pane.py  # Which sources show, sign-in and keys for each
    ├── visualizer.py     # Visualizer pane: modes, colors, settings
    ├── playlist_pane.py  # Queue pane: RADIO/MEDIA toggle, drag in and reorder
    ├── pane_manager.py   # Opens and closes the per-pane windows
    ├── pane_window.py    # Plain window hosting one pane
    ├── discover.py       # RadioBrowser search panel
    ├── controls.py       # Tabs, volume, record button, seek and timeshift bars
    ├── banner.py         # Section headers and tag chips
    ├── eq_strip.py       # Playing-state indicator
    ├── spectrum.py       # FFT band levels and smoothing for the visualizer
    ├── dnd.py            # Drag-and-drop payloads for the queue
    ├── dock_state.py     # Saves which panes are open
    ├── grouping.py       # Sort-pill grouping for show lists
    ├── toast.py          # In-app notices over the cover art
    ├── tooltips.py       # Hover text for rows
    ├── drawing.py, scroll_label.py, scrollmath.py, playlist_math.py, timefmt.py  # Small helpers
    └── common.py         # Stylesheet builder (flat CSS from the palette)
```

Key design decisions:

- mpv is driven over its JSON IPC socket, with no socat or pipes
- Desktop integration is optional at runtime: without mpv's MPRIS plugin or the D-Bus bindings, everything else still works
- Enrichment is cached with a 30-day TTL (an hour if Spotify couldn't be reached), under a lock, so one track is looked up once however many processes ask
- Station library is a plain JSON file; each records its play count and last play. The daemon, CLI and GUI all write it, taking turns through a lock file
- Sources are registered from an explicit import list, so a missing optional dependency in one cannot break the others
- `sqlch_gui` is a separate top-level package, not a subpackage of `sqlch` — it shares `sqlch.core`'s stores and sources but keeps its own IPC client and station-list code, since it needs groups, favorites and frequencies the CLI doesn't have

---

## Installation

### Nix (recommended)

The CLI is packaged as a Nix flake for `x86_64-linux`. The Nix build wraps the executable
with isolated dependencies and injects the MPRIS plugin path and mpv
binary — no system Python required.

**Run directly from GitHub (no clone required):**

```bash
nix run github:SW-philip/sqlch
```

**From a local checkout:**

```bash
git clone https://github.com/SW-philip/sqlch
cd sqlch
nix build
./result/bin/sqlch --help
```

**As a flake input:**

```nix
inputs.sqlch.url = "github:SW-philip/sqlch";

environment.systemPackages = [
  inputs.sqlch.packages.x86_64-linux.default
];
```

**GUI, via home-manager:** `flake.nix` also exports
`homeManagerModules.default`, which adds a `sqlch.gui` option:

```nix
sqlch.gui.enable = true;
sqlch.gui.palettePath = "/path/to/palette.sh";  # optional, see below
```

This installs `sqlch-gui` (launch) and `sqlch-gui-toggle` (spawn-or-kill,
meant for a keybind or launcher) plus an XDG desktop entry. It's not part
of `packages.default` — it's a home-manager-only module, since it needs
GTK4, PyGObject and numpy wired up at the session level
rather than a portable binary. It doesn't install the CLI, so add the package
above too, and start the daemon. The volume slider sets the system volume through
`wpctl`, and the YouTube pane needs `yt-dlp`; both have to be on your `PATH`.

### Python (development / virtualenv)

```bash
git clone https://github.com/SW-philip/sqlch
cd sqlch
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

Outside of Nix, playback needs `mpv` and `pkill` on `PATH` (or `MPV_BIN` set).
Recording needs `ffmpeg` and `ffprobe`, previewing over a playing stream needs
`ffplay`, and YouTube needs `yt-dlp`. The `sqlch` media controls need `pydbus`
and PyGObject in the virtualenv; without them the daemon logs a line and runs
without media controls. `SQLCH_MPRIS_PLUGIN` adds mpv's own MPRIS player.

There is no `sqlch-gui` command outside Nix. If the interpreter has GTK4,
PyGObject and numpy, run the GUI with `python -m sqlch_gui`.

---

## Usage

### Daemon

sqlch uses a background daemon for persistent playback state. Start it
once (or manage it with your init system):

```bash
sqlch daemon
```

The CLI talks to the daemon automatically if it's running, and falls
back to direct playback if not. The queue, recording, `next`/`prev` and every
source other than radio need the daemon.

### Playback

```bash
sqlch play <id|name|index|url>   # play a station by id, name, search index, or URL
sqlch play-last                  # resume the most recently played station
sqlch pause                      # toggle pause
sqlch stop                       # stop playback
sqlch next                       # next in the queue or your stations
sqlch prev
sqlch status                     # show current track and station
```

Playing a search result or a URL saves it to your library.

### Recording

```bash
sqlch record            # start a full-stream recording (status if already recording)
sqlch record --track    # start recording, rotating to a new file on each track change
sqlch record stop       # stop and finalize the current recording
```

Recording requires the daemon. mpv dumps the raw stream bytes bit-perfect
to a temp file; on finalize, sqlch remuxes it losslessly with
`ffmpeg -c copy` (no re-encode) into a tagged file under
`~/Music/radio/<station>/` (`recordings_dir` in `sqlch.json` moves it). A full
recording gets a `.tracklist.txt` next to it. `--track` mode finalizes and rotates to a new file
on every track change instead of waiting for a manual stop. The first and last
files are marked `(partial)`, since recording started or stopped mid-song.

### Spotify

```bash
sqlch spotify-login [--port N]   # log in (PKCE) to see your playlists and followed artists
sqlch spotify-logout
```

Register `http://127.0.0.1:<port>/callback` (default port 8888) on your
Spotify developer app once. Searching works without logging in.

### Queue

```bash
sqlch queue                      # list entries and the mode
sqlch queue add <id|name|url>    # queue a station
sqlch queue clear
sqlch mode [radio|media]         # show or set what next/prev walk
```

Items from the GUI sources are queued from the Playlist pane or a row's menu.
A queued station starts when the item before it finishes and flips the mode to
RADIO; flip back to MEDIA and the next queued item plays. Playing a station over
media (or switching to RADIO) parks the item; flip back to MEDIA and it resumes
where it left off. Dropping onto an empty, idle playlist plays right away.

Turn off autoplay in Spotify so it stops at the end of a track; sqlch then
advances the queue when Spotify stops after playing. Set
`sources.spotify.advance_queue` to `false` in `~/.config/sqlch/sqlch.json` to
leave Spotify alone. With autoplay on, Spotify moves on by itself and the queue
may not follow.

### Library

```bash
sqlch list                       # list saved stations
sqlch presets                    # stations that made it through probation
sqlch info <id>                  # show station details, and how probation is going
sqlch add <number|name>          # save a result of the last search
sqlch edit <id>                  # edit station metadata in $EDITOR
sqlch rm <id>                    # remove a station
```

### Discovery

```bash
sqlch search <query>             # search RadioBrowser, shows numbered results
sqlch play <index>               # play result by number from last search
sqlch preview <index|url>        # preview for 10s (ducks main volume if playing)
```

### TUI

```bash
sqlch tui
```

The TUI searches RadioBrowser and plays stations from the results or your
library, through the daemon when it's running. Enter plays the highlighted
row, `p` previews it, Space pauses, `s` stops, `a` adds the highlighted result
to the library, or every result ticked with `x`.

### GUI

```bash
sqlch-gui           # launch
sqlch-gui-toggle    # launch if not running, otherwise kill (for a keybind)
```

`sqlch-gui` is a small player window: cover art, station and track info,
previous tracks, codec/bitrate/buffer pills, record, stop, pause, volume, and
a progress or timeshift bar. Double-click the nameplate to collapse it. The
tabs open everything else as separate windows: Radio (Library with a pinned
Favorites section, plus Discover), Playlist, the visualizer, and each source.
It drives the same daemon as the CLI, so playback started from the CLI shows
up in the GUI and vice versa. Station rows in the Library panel periodically
probe their ICY StreamTitle in the background, so a row can show what's
currently playing before you switch to it.

Styling is generated at launch, and again whenever the file changes, by reading `export NAME="value"` lines
out of a `palette.sh` shell script — see `sqlch_gui/palette.py`'s
`_DEFAULTS` for the full key list and fallback values — rather than
hardcoded colors, so the app can be re-skinned by pointing
`SQLCH_GUI_PALETTE` at a different file.

### Podcasts

The Podcasts pane searches Apple Podcasts and, when a key is set,
Podcast Index at the same time. A show listed in both appears once.
Opening a show lists its latest 100 episodes from the RSS feed, newest first, and
they play through mpv. **Follow** saves a show to FOLLOWING (it doesn't announce new episodes); the star
marks favorite episodes. The sort pill groups show lists by SOURCE
(service, then genre), GENRE, or A–Z.

Apple needs no setup. To add Podcast Index, get a free key at
api.podcastindex.org and put it in `/run/secrets/podcastindex_env`
(or point `sources.podcasts.env_file` in `sqlch.json` elsewhere):

```bash
PODCASTINDEX_API_KEY=...
PODCASTINDEX_API_SECRET=...
```

---

## MPRIS2 / Desktop Integration

When built with Nix, sqlch registers as `org.mpris.MediaPlayer2.sqlch`
on the session D-Bus:

```bash
playerctl --player=sqlch status
playerctl --player=sqlch metadata
```

Waybar and similar bars can poll it directly. It reports whatever sqlch is
playing, from any source, and its play, pause, stop, next and previous act on
that. Volume changes via D-Bus are forwarded to mpv in real time. The Nix build
also loads mpv's own MPRIS plugin, so `playerctl -l` lists an `mpv` player too.

---

## Metadata Enrichment

When a new ICY stream title is detected, sqlch attempts enrichment in
this order:

1. **Spotify** — canonical artist name, album, year, genre, album art
2. **MusicBrainz** — album, year, genre tags (when Spotify has no match, no keys, or fails)

Results are cached for 30 days. Spotify uses the same keys as the Spotify
source: the Accounts pane, `/run/secrets/spotify_env`, or the environment:

```bash
export SPOTIFY_CLIENT_ID=...
export SPOTIFY_CLIENT_SECRET=...
```

MusicBrainz enrichment requires no credentials.

---

## Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `MPV_BIN` | `mpv` | Path to mpv binary |
| `SQLCH_MPRIS_PLUGIN` | *(unset)* | Path to mpv's MPRIS plugin, `mpris.so` (injected by Nix) |
| `SQLCH_YTDLP` | `yt-dlp` on `PATH` | Path to yt-dlp |
| `SQLCH_PLAYERCTL` | `playerctl` on `PATH` | Path to playerctl |
| `SQLCH_PW_RECORD` | `pw-record` | Path to pw-record, for the visualizer |
| `SQLCH_BRIDGE_URL` | *(unset)* | sqlch-http-bridge address; set, an idle GUI shows other hosts' playback |
| `SQLCH_SOURCES` | *(all)* | Comma-separated media sources to offer; the rest are left out |
| `SQLCH_LIBRESPOT_URL` | `http://localhost:3678` | go-librespot API address |
| `SQLCH_GUI_PALETTE` | `~/.config/waybar/palette.sh` | Path to the GUI's theme palette script |
| `SPOTIFY_CLIENT_ID` | *(unset)* | Spotify API client ID |
| `SPOTIFY_CLIENT_SECRET` | *(unset)* | Spotify API client secret |
| `SQLCH_SPOTIFY_BASE` | Spotify API | Override Spotify API base URL |
| `SQLCH_SPOTIFY_AUTH_BASE` | Spotify accounts | Override Spotify login base URL |
| `PODCASTINDEX_API_KEY` | *(unset)* | Podcast Index API key (overrides the secrets file) |
| `PODCASTINDEX_API_SECRET` | *(unset)* | Podcast Index API secret |
| `SQLCH_APPLE_PODCASTS_BASE` | Apple search API | Override Apple Podcasts search base URL |
| `SQLCH_PODCASTINDEX_BASE` | Podcast Index API | Override Podcast Index API base URL |
| `SQLCH_MUSICBRAINZ_BASE` | MusicBrainz API | Override MusicBrainz API base URL |
| `SQLCH_RADIOBROWSER_BASE` | RadioBrowser API | Override RadioBrowser API base URL |
| `EDITOR`, `VISUAL` | `nano` | Editor for `sqlch edit` |
| `XDG_CACHE_HOME` | `~/.cache` | Cache directory root |
| `XDG_DATA_HOME` | `~/.local/share` | Library directory root |
| `XDG_CONFIG_HOME` | `~/.config` | Config directory root |
| `XDG_STATE_HOME` | `~/.local/state` | GUI window and visualizer state |
| `XDG_RUNTIME_DIR` | `/tmp` | Socket directory root |

---

## Known issues

- **Spotify through the desktop app** has no progress bar or seeking, and *Play
  album* starts at the first track instead of the one you picked. go-librespot
  has none of these limits.
- **Previewing while Spotify plays** stops Spotify instead of ducking it.
- **Long Spotify lists are cut off** at 50 entries: a playlist's or album's
  tracks, an artist's albums.
- **Station names must be unique.** Ids are made from names, so playing a search
  result that shares a saved station's name plays the saved one. The GUI and CLI
  also build ids slightly differently, so adding the same station in both can
  list it twice.
- **Some station idents show as tracks**, when they don't start with the name the
  station is saved under. A station named exactly like an artist shows its own
  name for that artist's songs.
- **Volume set over D-Bus** goes back to full when a new mpv starts: on every
  station change, and between items that can't play gaplessly.
- **A recording is left unfinished if the daemon is killed.** The raw stream
  stays in `.incoming` in the recordings directory; `ffmpeg -c copy` rescues it.
- **The record button ignores other hosts.** While the GUI shows another host's
  playback, recording still means this one.
- **Jellyfin shows the first user's libraries** unless `sources.jellyfin.user_id`
  names another.

---

## Tests

```bash
nix develop -c python -m pytest tests
```

Use pytest: `unittest` skips the function-style tests without saying so. The
GUI tests need a Wayland display, and `tests/conftest.py` refuses a live one
(creating and destroying windows at test speed has crashed Pinnacle): run them
under a headless compositor such as `weston --backend=headless` with
`SQLCH_TEST_HEADLESS=1` set. `SQLCH_TEST_ALLOW_LIVE=1` overrides the guard and
runs them on your session anyway.

## Notes on development

AI-assisted tools were used throughout development as critical
collaborators — pressure-testing design decisions, interfaces, and
assumptions rather than accelerating output. The emphasis was on
clarity, separation of concerns, and predictable behavior over feature
breadth.
