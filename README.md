# sqlch

**sqlch** plays internet radio, podcasts, YouTube, Spotify, Jellyfin, and
local music and video on the Linux desktop. A background daemon owns playback;
a CLI, a Textual TUI, and **sqlch-gui** (a GTK4 Wayland app) all drive it.

The GUI's look and window model come from Winamp: a compact player, and a
small window per source that you place where you like. Snapping and docking are
left to the compositor.

![sqlch-gui: the player next to its Radio, Podcasts, Visualizer and Playlist windows](assets/sqlch-gui.png)

![The sqlch TUI: transport and library on the left, RadioBrowser search results on the right](assets/sqlch-tui.png)

## Features

- **Radio**: RadioBrowser search, a station library, and seeking back up to an
  hour in a live stream (less above roughly 350 kbps, where the 160 MB buffer
  fills first)
- **Recording** without re-encoding, optionally split into a file per track
- **Queue** across all sources, gapless between local, Jellyfin and podcast
  tracks, with ReplayGain
- **Stations at one volume**: the daemon listens to a minute of each now and
  then and plays it with one fixed gain, without compressing anything
- **Station curation**: a station added from a search is sampled for two to
  four weeks, and becomes a preset if it seems to be programmed by a person and
  plays things you haven't heard
- **Favorites, follows, and resume** for podcasts, YouTube channels and videos
- **Visualizer** with bars, waveform, radial, classic and scope modes
- **Media keys** and `playerctl --player=sqlch` through MPRIS2
- **Track info** for radio from Spotify, falling back to MusicBrainz

sqlch doesn't tag, transcode, or organize your files, and it doesn't play
Spotify audio itself: go-librespot or the Spotify desktop app does.

## Installation

### Nix

```bash
nix run github:SW-philip/sqlch
```

Or as a flake input (`x86_64-linux`):

```nix
inputs.sqlch.url = "github:SW-philip/sqlch";

environment.systemPackages = [
  inputs.sqlch.packages.x86_64-linux.default
];
```

The GUI is a separate home-manager module, `homeManagerModules.default`:

```nix
sqlch.gui.enable = true;
sqlch.gui.palettePath = "/path/to/palette.sh";           # optional
sqlch.gui.sources = [ "local" "youtube" "podcasts" ];    # optional, default all
```

It installs `sqlch-gui` and `sqlch-gui-toggle` (launch or kill, for a keybind),
but not the CLI or daemon, so add the package above too. It needs `wpctl` on
your `PATH` for the volume slider and `yt-dlp` for YouTube.

### Python

```bash
git clone https://github.com/SW-philip/sqlch
cd sqlch
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

| For | You need |
|---|---|
| Playback | `mpv`, `pkill` |
| Recording | `ffmpeg`, `ffprobe` |
| Previewing over a playing stream | `ffplay` |
| YouTube | `yt-dlp` |
| Media keys (MPRIS) | `pydbus`, PyGObject |
| GUI, run with `python -m sqlch_gui` | GTK4, PyGObject, numpy |

## Sources

| Source | Notes | Setup |
|---|---|---|
| **Radio** | Library and RadioBrowser | none |
| **Podcasts** | Apple Podcasts and Podcast Index; latest 100 episodes per show | optional Podcast Index key |
| **YouTube** | Search and followed channels, with notices for new uploads | none |
| **Spotify** | Search, your playlists and followed artists | API keys, plus a login for playlists |
| **Jellyfin** | Libraries and playlists | server and API key |
| **Local Library** | Music, by file and folder name | `~/Music`, or `sources.local.library_root` |
| **Local Video** | Plays in its own mpv window | `~/Videos`, or `sources.video.library_root` |

Settings go under `sources` in `~/.config/sqlch/sqlch.json`. Keys don't: enter
them in the GUI under Sources > Accounts (which also picks the sources shown),
or supply them like this:

- **Spotify**: `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET`, in the
  environment or `/run/secrets/spotify_env`. To log in, register
  `http://127.0.0.1:8888/callback` on your Spotify developer app and run
  `sqlch spotify-login [--port N]`.
- **Podcast Index**: `PODCASTINDEX_API_KEY` and `PODCASTINDEX_API_SECRET`, in the
  environment or `/run/secrets/podcastindex_env` (`sources.podcasts.env_file`
  moves it). Keys are free at api.podcastindex.org.
- **Jellyfin**: `sources.jellyfin.server`, with the key in
  `/run/secrets/jellyfin_api_key`.

## Usage

Start the daemon once, or from your init system:

```bash
sqlch daemon
```

Without it, the CLI and TUI can still play radio, but the queue, recording,
`next`/`prev` and the other sources need it.

```bash
# Playback
sqlch play <id|name|index|url>   # index is from the last search
sqlch play-last                  # most recently played station
sqlch pause                      # toggle
sqlch stop
sqlch next                       # next in the queue or your stations
sqlch prev
sqlch status

# Finding stations
sqlch search <query>
sqlch preview <index|url>        # play for 10s, ducking what's on
sqlch add <number|name>          # save a search result

# Library
sqlch list
sqlch presets                    # stations that passed curation
sqlch info <id>
sqlch edit <id>                  # opens $EDITOR
sqlch rm <id>

# Queue
sqlch queue
sqlch queue add <id|name|url>
sqlch queue clear
sqlch mode [radio|media]         # what next/prev walk

# Recording
sqlch record                     # start, or show status
sqlch record --track             # new file on each track change
sqlch record stop

# Interfaces
sqlch tui
sqlch-gui
```

Playing a search result or a URL saves it to your library.

**Recordings** go to `~/Music/radio/<station>/` (`recordings_dir` in
`sqlch.json` moves them). A full recording gets a `.tracklist.txt`; with
`--track`, the first and last files are marked `(partial)`.

**Queue modes:** playing a station over media, or switching to RADIO, parks the
media item; switching back to MEDIA resumes it. A queued station flips the mode
to RADIO when its turn comes.

**Spotify in the queue:** turn off autoplay in Spotify, or it moves on by itself
and the queue may not follow. Set `sources.spotify.advance_queue` to `false` to
stop sqlch advancing the queue when Spotify stops.

**TUI keys:** Enter plays, `p` previews, Space pauses, `s` stops, `x` ticks
results, `a` adds the ticked or highlighted ones.

**GUI previews:** the headphones button on a Discover result plays it for 10
seconds, over whatever is on; press it again to stop. Library stations have
*Preview* in their right-click menu.

**GUI theme:** colors are read from `export NAME="value"` lines in a
`palette.sh`, and reload when it changes. `_DEFAULTS` in
`sqlch_gui/palette.py` lists the keys.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `MPV_BIN` | `mpv` | mpv binary |
| `SQLCH_YTDLP` | `yt-dlp` | yt-dlp binary |
| `SQLCH_PLAYERCTL` | `playerctl` | playerctl binary |
| `SQLCH_PW_RECORD` | `pw-record` | pw-record binary, for the visualizer |
| `SQLCH_MPRIS_PLUGIN` | *(unset)* | mpv's `mpris.so`, which lists a second `mpv` player (set by the Nix build) |
| `SQLCH_SOURCES` | *(all)* | Comma-separated media sources to offer |
| `SQLCH_GUI_PALETTE` | `~/.config/waybar/palette.sh` | GUI theme file |
| `SQLCH_LIBRESPOT_URL` | `http://localhost:3678` | go-librespot API |
| `SQLCH_BRIDGE_URL` | *(unset)* | sqlch-http-bridge address; an idle GUI then shows other hosts' playback |

The XDG directory variables are respected. API base URLs can be overridden with
`SQLCH_{SPOTIFY,SPOTIFY_AUTH,APPLE_PODCASTS,PODCASTINDEX,MUSICBRAINZ,RADIOBROWSER}_BASE`.

## Known issues

- **Spotify through the desktop app** has no progress bar or seeking, and *Play
  album* starts at the first track. go-librespot has neither limit.
- **Previewing while Spotify plays** stops Spotify instead of ducking it.
- **Long Spotify lists are cut off** at 50 entries.
- **Station names must be unique.** A search result that shares a saved
  station's name plays the saved one. Adding the same station in both the GUI
  and CLI can list it twice.
- **Some station idents show as tracks**, when they don't start with the
  station's saved name. A station named exactly like an artist shows its own
  name for that artist's songs.
- **Volume set over D-Bus** resets when a new mpv starts, such as on a station
  change.
- **A recording is left unfinished if the daemon is killed.** The stream stays
  in `.incoming` in the recordings directory; `ffmpeg -c copy` rescues it.
- **The record button always records this host**, even while the GUI shows
  another's playback.
- **Jellyfin shows the first user's libraries** unless `sources.jellyfin.user_id`
  names another.

## Development

`sqlch/core` holds the daemon, playback and stores, `sqlch/sources` has one
module per media source, `sqlch/cli` and `sqlch/tui` are the terminal frontends,
and `sqlch_gui` is the GTK4 app. Frontends reach the daemon over a Unix socket,
and the daemon drives mpv over its JSON IPC socket.

```bash
nix develop -c python -m pytest tests
```

Use pytest: `unittest` silently skips the function-style tests. The GUI tests
refuse to run on a live Wayland display, because creating windows at test speed
has crashed a compositor. Run them under a headless one, such as
`weston --backend=headless`, with `SQLCH_TEST_HEADLESS=1`.
`SQLCH_TEST_ALLOW_LIVE=1` overrides the guard.

AI-assisted tools were used throughout development.
