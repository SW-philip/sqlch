"""Cairo and color helpers shared by the drawn widgets."""

import math


def rgb(hex_val: str) -> tuple[float, float, float]:
    """'#rrggbb' or '#rgb' as 0..1 floats."""
    h = hex_val.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return r, g, b


def rounded_rect(cr, x, y, w, h, r) -> None:
    r = min(w / 2.0, h / 2.0, r)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()
