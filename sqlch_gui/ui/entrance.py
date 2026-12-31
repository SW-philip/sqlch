"""How a window arrives: the card switches on like a receiver. A bright line draws
itself across, opens into the card, and the contents slide up one after another.

GTK CSS does the moving; this only starts it and cleans up. The card stays unlit
until the window has really drawn a frame, or a slow first frame would swallow
the start of the motion."""

import gi
gi.require_version('Gtk', '4.0')
from gi.repository import GLib, Gtk

OPEN_MS = 420   # the card is open; its contents start here
TOTAL_MS = 1050

UNLIT, ARRIVING = "unlit", "arriving"


def css(accent: str, shell: str) -> str:
    stagger = "".join(f"""
    .arriving .card > *:nth-child({n}),
    .pane.arriving > *:nth-child({n}) {{
        animation: sq-rise 320ms ease-out {OPEN_MS - 80 + n * 60}ms both;
    }}""" for n in range(1, 6))
    return f"""
    @keyframes sq-switch-on {{
        0%   {{ transform: scale(0.02, 0.008); background-color: {accent}; }}
        38%  {{ transform: scale(1, 0.008); background-color: {accent}; }}
        100% {{ transform: scale(1, 1); background-color: {shell}; }}
    }}
    @keyframes sq-light {{
        from {{ opacity: 0; }}
        to   {{ opacity: 1; }}
    }}
    @keyframes sq-rise {{
        from {{ opacity: 0; transform: translateY(14px); }}
        to   {{ opacity: 1; transform: translateY(0); }}
    }}
    .popup-window.{UNLIT} {{
        opacity: 0;
    }}
    .popup-window.{ARRIVING} {{
        animation: sq-switch-on {OPEN_MS}ms cubic-bezier(0.3, 0, 0.2, 1) both;
    }}
    .{ARRIVING} .card {{
        animation: sq-light 200ms ease-out {OPEN_MS - 120}ms both;
    }}
    {stagger}
    """


def play(window: Gtk.Window, card: Gtk.Widget, on_open=None) -> None:
    """Call before the window is first shown. on_open runs once the card is up,
    animated or not."""
    def opened():
        # not if it was closed meanwhile
        if on_open is not None and window.get_mapped():
            on_open()
        return False

    if not Gtk.Settings.get_default().get_property("gtk-enable-animations"):
        GLib.idle_add(opened)
        return

    card.add_css_class(UNLIT)
    frames = 0

    def settle():
        card.remove_css_class(ARRIVING)
        return False

    def tick(_card, _clock):
        nonlocal frames
        frames += 1
        if frames < 3:
            return True
        card.remove_css_class(UNLIT)
        card.add_css_class(ARRIVING)
        GLib.timeout_add(TOTAL_MS, settle)
        GLib.timeout_add(OPEN_MS, opened)
        return False

    card.add_tick_callback(tick)
