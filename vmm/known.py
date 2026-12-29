# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Our own short words about mods (manifests/known.json), and the user's own group and comment for each mod
(<data>\\settings.json 'mods'). Nothing here comes from a mod page."""
import json, re

from . import groups, theme

_cache = None


def by_page(mod_id):
    """{'name', 'about', 'group'} for a Nexus mod number, or {}."""
    global _cache
    if _cache is None:
        try:
            _cache = json.load(open(theme.resource('manifests', 'known.json'), encoding='utf-8'))['mods']
        except (OSError, ValueError, KeyError):
            _cache = {}
    return _cache.get(str(mod_id)) or {}


def of(m):
    k = by_page((m.get('nexus') or {}).get('mod_id'))
    return {'name': m.get('title') or k.get('name') or m['name'],
            'about': m.get('about') or k.get('about') or '', 'group': m.get('group') or k.get('group')}


def version(m):
    """The version as a player knows it: without the file number and build hash the library adds."""
    v = re.sub(r'-(?:f\d+|fix\d+|[0-9a-f]{8})$', '', str(m['version']))
    return '' if v.startswith('file-') or v.startswith('x64') else v


def mine(data, mod_id):
    return ((data.settings().get('mods') or {}).get(mod_id)) or {}


def set_mine(data, mod_id, **values):
    s = data.settings()
    d = s.setdefault('mods', {}).setdefault(mod_id, {})
    for k, v in values.items():
        d[k] = v
        if not v:
            d.pop(k)
    if not d:
        s['mods'].pop(mod_id)
    if not s['mods']:
        s.pop('mods')
    data.save_settings(s)


def group(data, m):
    k = of(m)
    g = groups.group_of(m, mine(data, m['id']).get('group'), k)
    return g if g in groups.ORDER else groups.OTHER
