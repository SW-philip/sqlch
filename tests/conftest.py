import os

import pytest


def live_display_reason(env=os.environ):
    """Why the GUI tests must not run here, or None. Windows created and torn
    down at test speed have crashed the live Pinnacle session."""
    if env.get("SQLCH_TEST_HEADLESS") == "1" or env.get("SQLCH_TEST_ALLOW_LIVE") == "1":
        return None
    live = [f"{k}={env[k]}" for k in ("WAYLAND_DISPLAY", "DISPLAY") if env.get(k)]
    if not live:
        return None
    return (f"refusing to run GUI tests on the live display ({', '.join(live)}). "
            "Run them under a headless compositor with SQLCH_TEST_HEADLESS=1, "
            "or set SQLCH_TEST_ALLOW_LIVE=1 to override.")


def pytest_sessionstart(session):
    reason = live_display_reason()
    if reason:
        pytest.exit(reason, returncode=2)
