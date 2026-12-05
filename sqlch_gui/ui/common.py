"""Shared UI styling: generates and installs the flat, swaync-style stylesheet."""

import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gtk, Gdk
from .. import palette

_css_provider: Gtk.CssProvider | None = None


def grip() -> Gtk.Label:
    """Subtle drag-handle glyph; styled by .dock-grip."""
    lbl = Gtk.Label(label="⋮⋮")
    lbl.add_css_class("dock-grip")
    return lbl


def _hex_to_rgb(hex_val: str) -> str:
    """Convert '#rrggbb' (or '#rgb') into a bare 'r, g, b' triple for rgba() strings."""
    h = hex_val.lstrip('#')
    if len(h) == 3:
        h = ''.join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"{r}, {g}, {b}"


def _build_css(colors: dict) -> str:
    """Build the app stylesheet from a palette color dict. Pure — no display,
    no side effects. Mirrors the vocabulary of ~/.config/swaync/style.css:
    flat fills, a hairline border, one soft drop; the hard-offset shadow and
    the faint fiber-noise live only on the outer .popup-window shell."""
    outline = colors.get('UMBRA', '#0f0e17')
    score = colors.get('LIGHT', '#e0def4')
    score_rgb = _hex_to_rgb(score)
    staff = colors.get('UMBRA_RGB', '15, 14, 23')

    stage = colors.get('DUSK', '#2a273f')
    wing = colors.get('FADE', '#393552')
    dim = colors.get('MURK', '#1a1828')
    hall = colors.get('NIGHT', '#232136')
    lyric = colors.get('DAWN', '#c9c5da')
    rest = colors.get('HAZE', '#908caa')
    root = colors.get('SUN', '#c4a7e7')
    accent = colors.get('MOON', '#9ccfd8')  # eww's $accent
    seventh = colors.get('STAR', '#3e8fb0')
    piano = colors.get('SPOT', '#f6c177')
    forte = colors.get('FLARE', '#eb6f92')
    sotto = colors.get('METEOR', '#ea9a97')

    a_drop = colors.get('UMBRA_A_DROP', '0.55')
    a_inset = colors.get('UMBRA_A_INSET_BOT', '0.30')

    # Josefin Sans everywhere, same as the eww notification panel; the
    # JetBrains Nerd Font stays as a glyph fallback for icons.
    mono = '"Josefin Sans", "JetBrainsMono Nerd Font", "DejaVu Sans", sans-serif'
    prop = mono  # kept as a separate name so a proportional face can be split out again
    # Smallest label size. Below ~10px logical, glyphs land on fractional
    # device pixels at 1.25x scale and strokes look broken; hierarchy below
    # body text comes from caps, weight, spacing and color instead.
    small = "0.85em"

    # Art-deco accent, shared with the eww panels: keylines, active tab and
    # nameplate in MOON (eww's $accent), not neutral score-tinted hairlines.
    root_rgb = _hex_to_rgb(accent)
    hairline = f"1px solid rgba({root_rgb}, 0.35)"
    # Now Playing card only: the plain hairline barely registers between
    # DUSK/FADE fills that sit close in lightness on several palettes.
    # A louder border (not a fill-color change) separates the player from
    # the shell without touching text-bearing surfaces -- see
    # docs/superpowers/specs/2026-09-17-sqlch-gui-depth-pass-design.md for
    # why the fill-contrast route (a layer-contrast ladder) was rejected.
    edge = f"2px solid rgba({root_rgb}, 0.55)"
    rule = f"1px solid rgba({score_rgb}, 0.13)"
    drop = f"0 2px 3px rgba({staff}, {a_drop})"
    recess = f"inset 0 2px 4px rgba({staff}, {a_inset})"
    press = f"inset 0 1px 3px rgba({staff}, 0.6)"
    shell_shadow = f"3px 4px 0 0 rgba({staff}, {a_drop})"
    shell_keyline = f"inset 0 0 0 4px {wing}, inset 0 0 0 5px rgba({root_rgb}, 0.35)"

    shell_noise = (
        "url(\"data:image/svg+xml;utf8,"
        "<svg xmlns='http://www.w3.org/2000/svg' width='90' height='90'>"
        "<filter id='craft'>"
        "<feTurbulence type='fractalNoise' baseFrequency='0.55' numOctaves='3' result='n'/>"
        "<feColorMatrix type='matrix' values='0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 0.06 0' in='n' result='fiber'/>"
        "<feBlend mode='multiply' in='SourceGraphic' in2='fiber'/>"
        "</filter>"
        "<rect width='100%25' height='100%25' filter='url(%23craft)' fill='transparent'/>"
        "</svg>\")"
    )

    return f"""
    window {{
        background-color: transparent;
        font-family: {mono};
        font-size: {colors.get('ARC', '12px')};
        color: {score};
    }}

    .popup-window {{
        background-color: {wing};
        background-image: {shell_noise};
        background-repeat: repeat;
        color: {score};
        font-family: {mono};
        border-radius: 18px;
        border: 1px solid {accent};
        box-shadow: {shell_keyline}, {shell_shadow};
        transition: box-shadow 60ms ease-out;
        margin: 2px 10px 10px 2px;
        padding: 2px;
    }}

    .sq-tab {{
        min-height: 30px;
        padding: 0;
        margin: 0;
        border-radius: 9px 9px 0 0;
        color: {lyric};
        background-color: {wing};
        background-image: none;
        border: {edge};
        border-bottom-width: 0;
        box-shadow: none;
        font-family: {mono};
        font-size: {small};
        font-weight: 700;
        letter-spacing: 0.2em;
    }}
    .sq-tab:hover {{
        background-color: {stage};
        color: {score};
    }}
    .sq-tab.active {{
        background-color: {accent};
        border-color: {accent};
        color: {outline};
    }}

    .card {{
        background-color: {stage};
        border-radius: 12px;
        padding: 4px;
        border: {edge};
        box-shadow: {drop};
        margin-bottom: 2px;
    }}

    .cover-art {{
        background-color: {wing};
        border-radius: 12px;
        border: {edge};
        min-width: 220px;
        min-height: 220px;
        box-shadow: {recess};
    }}
    .cover-glyph {{
        font-size: 38px;
        font-weight: 700;
        color: {lyric};
    }}

    .corner-tag {{
        font-family: {mono};
        font-weight: 700;
        font-size: {small};
        padding: 2px 6px;
        border-radius: 7px;
        border: {hairline};
        box-shadow: {drop};
        margin: 6px;
    }}
    .corner-tag-left {{
        background-color: {root};
        color: {outline};
    }}

    .corner-tag-right {{
        background-color: {seventh};
        color: {hall};
    }}
    .thumb {{
        border-radius: 5px;
        background-color: {dim};
    }}
    .thumb-tag {{
        margin: 3px;
        padding: 1px 4px;
        font-size: {small};
    }}
    .watch-bar trough {{
        background-color: {wing};
        border-radius: 2px;
        min-height: 3px;
    }}
    .watch-bar progress {{
        background-color: {score};
        border-radius: 2px;
        min-height: 3px;
    }}

    .toast {{
        font-family: {mono};
        font-weight: 700;
        font-size: {small};
        padding: 5px 10px;
        margin: 8px;
        border-radius: 9px;
        border: {hairline};
        background-color: {root};
        color: {outline};
    }}

    .section-pill {{
        font-family: {mono};
        font-size: {small};
        font-weight: 700;
        padding: 2px 8px;
        border-radius: 9px;
        border: {hairline};
        box-shadow: {drop};
        background: none;
        color: {root};
    }}
    .section-pill.active {{
        background-color: {root};
        color: {outline};
    }}
    .row-btn {{
        font-family: {mono};
        font-size: {small};
        /* Josefin caps ride high in the line box; sink them off the top border. */
        padding: 4px 6px 2px 6px;
        min-height: 0;
        border: {hairline};
        border-radius: 8px;
        box-shadow: {drop};
        background: none;
        color: {root};
    }}
    .section-pill:active, .row-btn:active {{
        box-shadow: {press};
    }}

    .list-plate {{
        background-color: {dim};
        border-radius: 12px;
        padding: 5px;
        border: {hairline};
        box-shadow: {recess};
    }}
    .list-plate row {{
        background: transparent;
    }}

    .list-header {{
        background-color: {stage};
        color: {score};
        font-family: {mono};
        font-weight: 700;
        border-radius: 7px;
        padding: 5px 8px;
        margin-bottom: 5px;
        border: {hairline};
        box-shadow: {drop};
    }}

    .station-row {{
        padding: 5px 7px;
        border-radius: 7px;
        margin-bottom: 3px;
        background-color: {stage};
        border: {hairline};
        box-shadow: {drop};
    }}
    .station-row:hover {{
        background-color: {wing};
    }}
    .station-row.active {{
        background-color: {seventh};
        color: {hall};
        border-color: {root};
    }}
    .station-row.active label {{
        color: {hall};
    }}
    .station-freq {{
        color: {lyric};
        font-weight: 700;
        font-family: {mono};
    }}
    .station-row.active .station-freq {{
        color: {hall};
    }}
    .station-live {{
        font-size: {small};
        color: {seventh};
    }}
    /* Josefin's line box is exactly 1em (ascent 0.75) but accented caps reach
       0.90, and a ScrolledWindow clips to its allocation. Plain labels don't
       clip, so only the marquee needs the room. */
    .scroll-text {{
        line-height: 1.35;
    }}
    .station-row.active .station-live {{
        color: {hall};
    }}
    .station-row.active .tag-chip label {{
        color: {lyric};
    }}

    .control-btn {{
        border-radius: 7px;
        min-width: 28px;
        min-height: 28px;
        padding: 0;
        background-color: {wing};
        background-image: none;
        color: {score};
        border: {edge};
        /* The shell's hard offset (same as waybar / lock / greeter), with
           margin reserving its footprint. Pressing trades the right/bottom
           margin for left/top so the button lands on its shadow without
           neighbors reflowing. */
        box-shadow: {shell_shadow};
        margin: 0 3px 4px 0;
        transition: margin 60ms ease-out, box-shadow 60ms ease-out;
    }}
    .control-btn:hover {{
        background-color: {stage};
        border-color: rgba({score_rgb}, 0.55);
    }}
    .control-btn:active {{
        box-shadow: none;
        margin: 4px 0 0 3px;
    }}
    .control-btn.primary {{
        min-width: 52px;
        min-height: 22px;
        background-color: {piano};
        background-image: none;
        color: {hall};
    }}
    .control-btn.primary:hover {{
        background-color: {forte};
        color: {hall};
    }}

    .meta-title {{
        font-family: {prop};
        font-size: 1.05em;
        font-weight: 700;
        color: {score};
    }}
    .meta-artist {{
        font-family: {prop};
        font-size: 0.9em;
        color: {forte};
    }}
    .meta-genre {{
        font-family: {mono};
        font-size: 0.85em;
        color: {root};
    }}

    .thread-label {{
        font-family: {mono};
        font-size: {small};
        color: rgba({score_rgb}, 0.28);
    }}
    .thread-label.lit {{
        color: {root};
        font-weight: 700;
    }}

    .tech-badge, .tag-chip {{
        font-family: {mono};
        font-weight: 700;
        font-size: {small};
        background-color: {wing};
        background-image: none;
        color: {lyric};
        padding: 2px 7px;
        border-radius: 7px;
        border: {hairline};
        box-shadow: {drop};
    }}
    .tag-chip:hover {{
        background-color: {stage};
        color: {score};
    }}
    .tag-chip.country {{
        color: {sotto};
    }}
    .tech-badge.rec-badge {{
        background-color: {forte};
        color: {hall};
    }}

    .small-badge {{
        font-family: {mono};
        font-weight: 700;
        font-size: {small};
        background-color: {dim};
        color: {root};
        padding: 2px 6px;
        border-radius: 6px;
    }}

    .section-rule {{
        border-top: {rule};
        margin: 20px 4px 8px;
        padding: 8px 2px 0;
    }}
    .section-rule label {{
        color: {lyric};
        font-family: {mono};
        font-weight: 700;
        font-size: {small};
        letter-spacing: 0.3em;
    }}
    .section-rule.gold label {{
        color: {root};
    }}

    .pennant-btn {{
        background: transparent;
        border: none;
        box-shadow: none;
        padding: 0;
    }}
    .pennant-btn:hover {{
        background: transparent;
    }}

    .knob-tag {{
        font-family: {mono};
        font-weight: 700;
        font-size: {small};
        color: {rest};
        letter-spacing: 0.05em;
    }}

    .sq-header {{
        padding: 2px 2px 0 2px;
    }}
    .sq-nameplate {{
        font-family: {mono};
        font-size: {small};
        font-weight: 700;
        letter-spacing: 0.4em;
        color: {accent};
        margin: 4px 4px 0 4px;
    }}
    window.dock-overlay, .dock-overlay {{
        background: transparent;
    }}
    .dock-handle {{
        padding: 6px 8px 4px 10px;
    }}
    .dock-title {{
        font-family: {mono};
        font-size: {small};
        font-weight: 700;
        letter-spacing: 0.4em;
        color: {accent};
    }}
    .dock-close {{
        min-width: 20px;
        min-height: 20px;
        padding: 0;
        color: {rest};
        background: transparent;
        border: none;
        box-shadow: none;
    }}
    .dock-close:hover {{
        color: {score};
    }}
    .dock-grip {{
        font-family: {mono};
        font-size: {small};
        color: {rest};
        opacity: 0.5;
    }}
    .sq-nameplate-row .dock-grip {{
        margin: 4px 6px 0 0;
    }}
    .sq-nameplate-row:hover .dock-grip,
    .dock-handle:hover .dock-grip {{
        color: {score};
        opacity: 1;
    }}
    .popup-window.dock-flash {{
        box-shadow: 0 0 0 2px {score}, 0 0 12px 2px rgba({root_rgb}, 0.7), {shell_shadow};
    }}
    .popup-window.dock-max {{
        border-radius: 12px;
    }}
    .popup-window.dock-full {{
        border-radius: 0;
        box-shadow: none;
        background-image: none;
    }}
    .vis-canvas {{
        margin: 4px 10px 10px 10px;
    }}
    .dock-full .vis-canvas {{
        margin: 24px;
    }}
    .vis-settings {{
        padding: 8px 10px 10px 10px;
        border-top: {hairline};
    }}
    .vis-label {{
        font-family: {mono};
        font-size: {small};
        font-weight: 700;
        letter-spacing: 0.3em;
        color: {rest};
    }}
    .sq-plate {{
        padding: 6px 4px 8px 4px;
    }}
    .sq-plate.stale .sq-track,
    .sq-plate.stale .sq-station,
    .sq-plate.offline .sq-track {{
        opacity: 0.5;
    }}
    .sq-plate.offline .sq-station {{
        opacity: 1;
    }}
    .sq-led {{
        min-width: 9px;
        min-height: 9px;
        border-radius: 9999px;
        background-color: {score};
        box-shadow: 0 0 6px rgba({score_rgb}, 0.6);
    }}
    .sq-plate.offline .sq-led {{
        background-color: transparent;
        border: 1px solid {rest};
        box-shadow: none;
    }}
    .sq-track {{
        padding: 2px 0 1px 0;
        font-family: {prop};
        font-size: 1.1em;
        font-weight: 700;
        color: {score};
    }}
    .sq-station {{
        padding: 1px 0 2px 0;
        font-family: {mono};
        font-size: {small};
        font-style: italic;
        color: {lyric};
    }}
    .sq-tabs {{
        border-bottom: 2px solid {accent};
    }}
    .sq-source-row {{
        font-family: {mono};
        font-size: {small};
        letter-spacing: 0.1em;
        color: {lyric};
    }}
    .sq-source-row:hover {{
        color: {score};
    }}
    .sq-source-off {{
        opacity: 0.55;
    }}

    popover.context-menu > contents {{
        background-color: {stage};
        background-image: none;
        color: {score};
        border-radius: 12px;
        border: {hairline};
        box-shadow: 0 4px 12px rgba({staff}, {a_drop});
        padding: 10px;
    }}
    popover.context-menu > arrow {{
        background-color: {stage};
        border: {hairline};
    }}
    .context-menu label {{
        color: {score};
        font-family: {mono};
        font-size: 0.85em;
        font-weight: 700;
        margin-top: 4px;
    }}
    /* Same Josefin overflow as .scroll-text: GtkText clips to its own node,
       so entry padding can't help; the room has to be on the text node. */
    entry > text {{
        padding: 3px 0;
    }}
    .context-menu entry {{
        background-color: {dim};
        color: {score};
        border-radius: 7px;
        padding: 6px;
        border: {hairline};
        box-shadow: {recess};
    }}
    .context-menu entry:focus-within {{
        border: 1px solid {root};
    }}
    .context-menu separator {{
        background-color: rgba({score_rgb}, 0.13);
        min-height: 1px;
        margin: 6px 0;
    }}

    .menu-btn {{
        padding: 6px 8px;
        border-radius: 7px;
        color: {score};
        background-color: {wing};
        background-image: none;
        border: {hairline};
        box-shadow: {drop};
    }}
    .menu-btn:hover {{
        background-color: {stage};
    }}
    .menu-btn:active {{
        box-shadow: {press};
    }}
    .menu-btn.destructive-action {{
        color: {forte};
    }}
    .menu-btn.destructive-action:hover {{
        background-color: {forte};
        color: {hall};
    }}

    .field-entry {{
        background-color: {dim};
        background-image: none;
        color: {score};
        border-radius: 7px;
        padding: 5px 8px;
        border: {hairline};
        box-shadow: {recess};
    }}
    .field-entry:focus-within {{
        border: 1px solid {root};
    }}

    .acct-help {{
        color: {lyric};
        font-size: {small};
    }}

    .search-btn {{
        border-radius: 7px;
        padding: 5px 10px;
        border: {hairline};
        box-shadow: {drop};
        background-image: none;
        background-color: {wing};
        color: {score};
        font-family: {mono};
        font-weight: 700;
    }}
    .search-btn:hover {{
        background-color: {stage};
    }}

    .load-more-row {{
        border-radius: 7px;
        padding: 6px 10px;
        margin-top: 4px;
        border: {hairline};
        box-shadow: {drop};
        background-image: none;
        background-color: {wing};
        color: {lyric};
        font-family: {mono};
        font-weight: 700;
        font-size: {small};
    }}
    .load-more-row:hover {{
        background-color: {stage};
        color: {score};
    }}
    .load-more-row:disabled {{
        opacity: 0.55;
    }}

    .info-panel {{
        background-color: {stage};
        border-radius: 12px;
        border: {edge};
        box-shadow: {recess};
        padding: 8px;
    }}
    .info-panel.stale, .cover-art.stale {{
        opacity: 0.5;
    }}
    .info-line {{
        font-family: {mono};
        font-size: {small};
        font-weight: 700;
        color: {lyric};
    }}
    .seek-bar scale trough {{
        background-color: {wing};
        border-radius: 2px;
        min-height: 4px;
    }}
    .seek-bar scale highlight {{
        background-color: {score};
    }}
    .seek-bar scale slider {{
        background-color: {score};
        min-width: 10px;
        min-height: 10px;
    }}
    .timeline-btn {{
        min-height: 0;
        min-width: 0;
        padding: 0 5px;
        font-family: {mono};
        font-size: {small};
        color: {rest};
        background: transparent;
        box-shadow: none;
    }}
    .seek-time {{
        font-family: {mono};
        font-size: {small};
        color: {rest};
    }}
    """


def load_custom_css():
    global _css_provider
    css = _build_css(palette.load())

    display = Gdk.Display.get_default()
    if _css_provider is not None:
        Gtk.StyleContext.remove_provider_for_display(display, _css_provider)
    _css_provider = Gtk.CssProvider()
    _css_provider.load_from_string(css)
    Gtk.StyleContext.add_provider_for_display(
        display,
        _css_provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
