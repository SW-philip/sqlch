"""The player window: a borderless toplevel holding the Now Playing card, plus
the loop that polls the daemon. The panes are windows of their own, see
pane_manager.py."""

import threading
import time

import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gdk, Gtk, GLib, Gio

from .. import daemon, fleet, metadata, palette
from . import entrance
from .common import load_custom_css
from .header import next_connected
from .now_playing import NowPlayingPanel
from .station_list import StationListPanel
from .discover import DiscoverPanel
from .radio_pane import RadioPane
from .accounts_pane import AccountsPane
from .playlist_pane import PlaylistPane
from .visualizer import VisualizerPane
from .pane_manager import PaneManager
from .source_pane import SourcePane
from sqlch.sources import REGISTRY as SOURCES, hidden, safe_available


class SqlchPopupWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app)
        # The title is how the compositor tells the player from the panes.
        self.set_title("sqlch-gui player")
        self.set_decorated(False)
        # Fixed card: double-clicking the nameplate must collapse, not maximize.
        self.set_resizable(False)
        self.add_css_class("dock-overlay")
        self._missed_polls = 0

        load_custom_css()

        self.now_playing = NowPlayingPanel(self)
        self.station_list = StationListPanel(self)
        self.discover = DiscoverPanel(self)
        self.radio = RadioPane(self.station_list, self.discover)

        self.card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.card.add_css_class("popup-window")
        self.card.append(self.now_playing)
        # Any part of the card that isn't a control drags the window: children
        # that take presses (buttons, tabs, sliders) win over the handle.
        self.drag = Gtk.WindowHandle()
        self.drag.set_child(self.card)
        self.set_child(self.drag)

        panels = {"radio": self.radio, "playlist": lambda: PlaylistPane(self),
                  "visualizer": VisualizerPane,
                  "accounts": lambda: AccountsPane(on_changed=self.accounts_changed)}
        titles = {"accounts": "ACCOUNTS", "visualizer": "VISUALIZER"}
        for name, src in SOURCES.items():
            panels[name] = lambda s=src: SourcePane(self, s)
            titles[name] = src.TITLE
        self._set_nav_sources()

        self.panes = PaneManager(
            app, self, panels=panels, titles=titles,
            nav=self.now_playing.nav_column,
            on_shown={"radio": self.radio.on_shown},
            on_hidden={"radio": self.radio.on_hidden},
            expandable=("visualizer",),
        )
        self.now_playing.connect("nav-toggled", lambda _p, name: self.panes.toggle(name))

        # Double-click on the nameplate collapses. Capture phase: a single
        # press stays unclaimed so the WindowHandle can still start a move;
        # the second press is claimed so the handle doesn't also maximize.
        self._collapse_click = Gtk.GestureClick()
        self._collapse_click.set_button(Gdk.BUTTON_PRIMARY)
        self._collapse_click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._collapse_click.connect("pressed", self._on_nameplate_pressed)
        self.now_playing.header.nameplate_row.add_controller(self._collapse_click)

        # Unmap/remap (minimize, output hotplug) must not reopen panes the
        # user closed since startup, so restore only on the first map.
        self._map_handler = self.connect("map", self._on_first_map)

        self._keep_running = True
        threading.Thread(target=self._daemon_monitor_loop, daemon=True).start()

        # re-skin live when the system theme rewrites palette.sh
        self._pal_reload_pending = False
        pal_file = Gio.File.new_for_path(palette.palette_path())
        self._pal_monitor = pal_file.monitor_file(Gio.FileMonitorFlags.NONE, None)
        self._pal_monitor.connect("changed", self._on_palette_changed)

        self.connect("close-request", self.on_close_request)

    def _on_nameplate_pressed(self, gesture, n_press, _x, _y):
        if n_press == 2:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.panes.toggle_collapsed()

    def _on_first_map(self, _w):
        self.disconnect(self._map_handler)
        # Panes wait for the card: building them would make its opening stutter.
        entrance.play(self, self.card, on_open=self.panes.show_saved)

    def _set_nav_sources(self):
        off = hidden()
        self.now_playing.nav_column.set_sources([
            {"name": n, "label": s.LABEL, "available": safe_available(s), "hint": s.HINT}
            for n, s in SOURCES.items() if n not in off]
            + [{"name": "accounts", "label": "Accounts", "available": True, "hint": ""}])

    def accounts_changed(self):
        self._set_nav_sources()
        for name in hidden() & set(SOURCES):
            if self.panes.state[name]["open"]:
                self.panes.hide(name)
        for name in SOURCES:
            panel = self.panes.panel(name)
            if panel is not None:
                panel.reset()

    def trigger_library_refresh(self):
        self.station_list.refresh()

    def _on_palette_changed(self, monitor, file, other_file, event_type):
        # theme switchers rewrite the file in bursts; reload once
        if self._pal_reload_pending:
            return
        self._pal_reload_pending = True
        GLib.timeout_add(300, self._reload_palette)

    def _reload_palette(self) -> bool:
        self._pal_reload_pending = False
        load_custom_css()
        self.station_list.refresh()
        self.now_playing.vol_meter.queue_draw()
        vis = self.panes.panel("visualizer")
        if vis is not None:
            vis.reload_palette()
        return False

    def on_close_request(self, win):
        self._keep_running = False
        self.panes.shutdown()

    def _daemon_monitor_loop(self):
        tick = 0
        remote = None
        while self._keep_running:
            resp = daemon.send({"cmd": "status"})
            icy = metadata.get_icy_track()
            vol, muted = daemon.get_vol_state()
            bitrate = daemon.get_stream_bitrate()
            fmt = daemon.get_stream_format()
            buffer = daemon.get_stream_buffer()
            # Only an idle host shows another's playback. The bridge waits on
            # every peer, so ask every few ticks and keep the answer between.
            if resp and resp.get("current"):
                remote = None
            elif tick % 3 == 0:
                remote = fleet.remote_playing()

            GLib.idle_add(
                self._apply_daemon_state,
                resp, icy, vol, muted, bitrate, fmt, buffer, remote
            )
            tick += 1
            if tick % 5 == 0:
                GLib.idle_add(self._show_notices, daemon.send({"cmd": "drain_notices"}))
            time.sleep(1.0)

    def _show_notices(self, resp) -> bool:
        if self._keep_running and resp and resp.get("ok"):
            for text in resp.get("notices") or []:
                self.now_playing.show_toast(text)
        return False

    def _apply_daemon_state(self, resp, icy, vol, muted, bitrate, fmt, buffer,
                            remote=None) -> bool:
        if not self._keep_running:
            return False
        self._missed_polls, connected = next_connected(
            self._missed_polls, resp is not None)
        self.now_playing.set_connected(connected)
        recording = resp.get("recording") if resp else None
        self.discover.set_preview(resp.get("preview") if resp else None)
        host = None
        if remote and connected:
            # The card shows the other host's playback as if it were local;
            # stream pills and recording describe this host's player, so blank them.
            host, resp = remote
            icy, bitrate, fmt, buffer, recording = (None, None), None, None, None, None
        self.now_playing.set_remote_host(host)
        self.now_playing.update(resp, icy=icy)
        playing = bool(resp and resp.get("ok") and resp.get("current"))
        self.now_playing.update_indicators(
            bitrate, vol, muted, playing,
            recording=recording, fmt=fmt, buffer=buffer,
            paused=bool(resp and resp.get("paused")),
        )
        artist, title = self.now_playing.get_current_track()
        self.station_list.set_active(self.now_playing.get_current_id(), artist, title)
        return False
