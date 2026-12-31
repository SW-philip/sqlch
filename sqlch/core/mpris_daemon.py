"""Publishes playback as org.mpris.MediaPlayer2.sqlch on the session D-Bus,
polling the player for its state and enriching a station's ICY titles
(Spotify, MusicBrainz)."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from gi.repository import GLib
from pydbus import SessionBus
from pydbus.generic import signal

from sqlch.core import enrich, library, player, transport
from sqlch.core.player import mpv_get, mpv_command
from sqlch.core.tracks import is_station_ident, parse_icy

log = logging.getLogger(__name__)

POLL_SECS = 1.0

# ---- constants ----

BUS_NAME = "org.mpris.MediaPlayer2.sqlch"
OBJ_PATH = "/org/mpris/MediaPlayer2"

MPRIS_XML = """
<node>
  <interface name="org.freedesktop.DBus.Properties">
    <method name="Get">
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="v" direction="out"/>
    </method>
    <method name="Set">
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="v" direction="in"/>
    </method>
    <method name="GetAll">
      <arg type="s" direction="in"/>
      <arg type="a{sv}" direction="out"/>
    </method>
    <signal name="PropertiesChanged">
      <arg type="s"/>
      <arg type="a{sv}"/>
      <arg type="as"/>
    </signal>
  </interface>

  <interface name="org.mpris.MediaPlayer2">
    <property name="CanQuit"       type="b"  access="read"/>
    <property name="CanRaise"      type="b"  access="read"/>
    <property name="HasTrackList"  type="b"  access="read"/>
    <property name="Identity"      type="s"  access="read"/>
    <property name="DesktopEntry"  type="s"  access="read"/>
    <property name="SupportedUriSchemes" type="as" access="read"/>
    <property name="SupportedMimeTypes"  type="as" access="read"/>
    <method name="Raise"/>
    <method name="Quit"/>
  </interface>

  <interface name="org.mpris.MediaPlayer2.Player">
    <method name="Play"/>
    <method name="Pause"/>
    <method name="PlayPause"/>
    <method name="Stop"/>
    <method name="Next"/>
    <method name="Previous"/>
    <property name="PlaybackStatus" type="s"  access="read"/>
    <property name="Metadata"       type="a{sv}" access="read"/>
    <property name="Volume"         type="d"  access="readwrite"/>
    <property name="Position"       type="x"  access="read"/>
    <property name="CanControl"     type="b"  access="read"/>
    <property type="b" name="CanPlay"       access="read"/>
    <property type="b" name="CanPause"      access="read"/>
    <property type="b" name="CanSeek"       access="read"/>
    <property type="b" name="CanGoNext"     access="read"/>
    <property type="b" name="CanGoPrevious" access="read"/>
  </interface>
</node>
"""

# ---- GLib variants ----

def V(sig: str, value: Any) -> GLib.Variant:
    return GLib.Variant(sig, value)


def _to_variant(value: Any) -> GLib.Variant:
    if isinstance(value, bool):
        return V("b", value)
    if isinstance(value, int):
        return V("x", value)
    if isinstance(value, float):
        return V("d", value)
    if isinstance(value, list):
        return V("as", value)
    return V("s", str(value))


def dict_to_a_sv(d: dict[str, Any]) -> GLib.Variant:
    out = {}
    for k, v in d.items():
        if v is None:
            continue
        if k == "mpris:trackid":
            out[k] = V("o", v)
        else:
            out[k] = _to_variant(v)
    return V("a{sv}", out)


# ---- D-Bus object ----

class SQLCHMPRIS:
    PropertiesChanged = signal()

    # --- MediaPlayer2 static properties ---
    CanQuit             = False
    CanRaise            = False
    HasTrackList        = False
    Identity            = "SQLCH"
    DesktopEntry        = "sqlch"
    SupportedUriSchemes = ["http", "https"]
    SupportedMimeTypes  = ["audio/mpeg", "audio/ogg", "audio/aac"]
    CanControl          = True
    CanPlay             = True
    CanPause            = True
    CanSeek             = False

    def __init__(self) -> None:
        self._playback_status: str = "Stopped"
        self._metadata: dict[str, Any] = {}
        self._volume: float = 1.0
        self._shown: tuple | None = None  # what _metadata describes
        self._stop = threading.Event()

    # --- org.freedesktop.DBus.Properties ---

    def Get(self, interface: str, prop: str) -> GLib.Variant:
        if not hasattr(self, prop):
            return V("s", "")
        val = getattr(self, prop)
        if interface == "org.mpris.MediaPlayer2.Player" and prop == "Metadata":
            return dict_to_a_sv(val)
        return _to_variant(val)

    def Set(self, iface: str, prop: str, value: Any) -> None:
        if iface == "org.mpris.MediaPlayer2.Player" and prop == "Volume":
            self.Volume = float(value)
            return
        raise Exception("org.freedesktop.DBus.Error.PropertyReadOnly")

    def GetAll(self, interface: str) -> dict[str, GLib.Variant]:
        props: dict[str, GLib.Variant] = {}
        for attr in dir(self):
            if attr.startswith("_"):
                continue
            try:
                val = getattr(self, attr)
            except Exception:
                continue
            if callable(val):
                continue
            if interface.endswith("Player") and attr == "Metadata":
                props[attr] = dict_to_a_sv(val)
            else:
                props[attr] = _to_variant(val)
        return props

    def Introspect(self):
        return MPRIS_XML

    # --- Player properties ---

    @property
    def PlaybackStatus(self) -> str:
        return self._playback_status

    @property
    def Metadata(self) -> dict[str, Any]:
        return self._metadata

    @property
    def Volume(self) -> float:
        vol = mpv_get("volume")
        return self._volume if vol is None else vol / 100

    @Volume.setter
    def Volume(self, v: float) -> None:
        self._volume = max(0.0, float(v))
        mpv_command("set_property", "volume", str(self._volume * 100))
        self._emit_changed({"Volume": V("d", self._volume)})

    @property
    def Position(self) -> int:
        t = mpv_get("playback-time")
        return int(float(t) * 1_000_000) if t is not None else 0

    @property
    def CanGoNext(self) -> bool:
        return transport.can_go_next()

    @property
    def CanGoPrevious(self) -> bool:
        return transport.can_go_previous()

    # --- Player commands ---

    def Play(self) -> None:
        if player.current() and player.is_paused():
            self.PlayPause()

    def Pause(self) -> None:
        if player.current() and not player.is_paused():
            self.PlayPause()

    def PlayPause(self) -> None:
        player.pause()
        self._set_status(self._read_status())

    def Stop(self) -> None:
        transport.stop()
        self._set_status("Stopped")

    def Next(self) -> None:
        transport.next_cmd()

    def Previous(self) -> None:
        transport.prev_cmd()

    def Raise(self) -> None:
        pass

    def Quit(self) -> None:
        self._stop.set()

    # --- Internal helpers ---

    def _set_status(self, status: str) -> None:
        if status != self._playback_status:
            self._playback_status = status
            self._emit_changed({"PlaybackStatus": V("s", self._playback_status)})

    def _emit_changed(self, changed: dict[str, GLib.Variant]) -> None:
        """Emit PropertiesChanged on the GLib main loop."""
        def _emit() -> bool:
            self.PropertiesChanged("org.mpris.MediaPlayer2.Player", changed, [])
            return False  # one-shot idle callback
        GLib.idle_add(_emit)

    def _read_status(self) -> str:
        # without a current item mpv may still be playing, left by the CLI or
        # by a daemon that was restarted
        if player.current() is None and mpv_get("idle-active") is not False:
            return "Stopped"
        return "Paused" if player.is_paused() else "Playing"

    def _set_metadata(self, title: str | None, artist: str | None, album: str | None,
                      art: str | None = None, genres: list | None = None,
                      year: Any = None) -> None:
        meta: dict[str, Any] = {
            "mpris:trackid": "/org/mpris/MediaPlayer2/Track/0",
            "xesam:title": title or "",
            "xesam:artist": [artist] if artist else [],
        }
        if album:
            meta["xesam:album"] = album
        if genres:
            meta["xesam:genre"] = genres
        if year:
            meta["xesam:contentCreated"] = str(year)
        if art:
            meta["mpris:artUrl"] = Path(art).as_uri() if art.startswith("/") else art
        self._metadata = meta
        self._emit_changed({"Metadata": dict_to_a_sv(meta)})

    def _enrich(self, shown: tuple, artist: str, track: str, station: str) -> None:
        meta = enrich.enrich_track(artist, track)
        if self._shown != shown:
            return  # the track changed while the lookup ran
        self._set_metadata(meta.get("track") or track, meta.get("artist") or artist,
                           meta.get("album") or station, art=meta.get("cover"),
                           genres=meta.get("genres"), year=meta.get("year"))

    # --- Watcher thread ---

    def poll(self) -> None:
        """Publish what changed in the player since the last call."""
        status = self._read_status()
        self._set_status(status)
        if status == "Stopped":
            if self._shown is not None:
                self._shown, self._metadata = None, {}
                self._emit_changed({"Metadata": dict_to_a_sv({})})
            return

        cur = player.current()
        item = cur["item"] if cur else library.last_played_station() or {}
        if cur and cur.get("type") == "item":
            shown = (item.get("source"), item.get("id"), item.get("art"))
            if shown != self._shown:
                self._shown = shown
                self._set_metadata(item.get("title"), item.get("artist"), item.get("album"),
                                   art=item.get("art"))
            return

        meta = mpv_get("metadata") or {}
        icy = meta.get("icy-title") or meta.get("title") or ""
        shown = ("radio", item.get("id"), icy)
        if shown == self._shown:
            return
        self._shown = shown
        station = item.get("name") or "Radio"
        artist, track = parse_icy(icy)
        if not track or is_station_ident(artist, track, station):
            self._set_metadata(station, None, None)
            return
        self._set_metadata(track, artist, station)
        threading.Thread(target=self._enrich, args=(shown, artist or "", track, station),
                         daemon=True).start()

    def start_watcher(self) -> None:
        def _run() -> None:
            while not self._stop.wait(POLL_SECS):
                try:
                    self.poll()
                except Exception:
                    log.exception("mpris poll failed")

        threading.Thread(target=_run, daemon=True, name="mpris-watcher").start()


SQLCHMPRIS.__doc__ = MPRIS_XML  # pydbus reads the interface from here


def main() -> None:
    bus = SessionBus()
    mpris = SQLCHMPRIS()
    bus.publish(BUS_NAME, (OBJ_PATH, mpris))
    mpris.start_watcher()
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
