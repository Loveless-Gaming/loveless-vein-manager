# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""How the window looks and reads: the user's choices under Options, kept in <data>\\settings.json as 'look'."""
SIZES = (100, 115, 130, 150, 175)
THEMES = (('night', 'Night (dark)'), ('day', 'Daylight (light)'), ('contrast', 'High contrast'))
DEFAULT = {'size': 100, 'theme': 'night', 'safe_colours': False, 'clear_font': False, 'bold': False, 'roomy': False, 'art': True}


def load(data):
    """The saved choices; anything missing or odd falls back to the default."""
    raw = data.settings().get('look') if data else None
    out = dict(DEFAULT)
    for k, v in (raw if isinstance(raw, dict) else {}).items():
        if k == 'size' and v in SIZES or k == 'theme' and v in dict(THEMES) or k in DEFAULT and k not in ('size', 'theme') and isinstance(v, bool):
            out[k] = v
    return out


def save(data, look):
    s = data.settings()
    s['look'] = {k: v for k, v in look.items() if DEFAULT.get(k) != v}
    if not s['look']:
        s.pop('look')
    data.save_settings(s)
