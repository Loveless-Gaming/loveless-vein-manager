# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Which settings files the editor offers, how to read them as (key, value, kind, comment) rows, and how a row edit
becomes a typed change. Writes go elsewhere: game-folder files under Binaries through Session.plan_fix (ledger, overlay
if managed), Saved\Config files through extedit."""
import glob, json, os

from .core import WIN64, rel_key
from . import inicfg, luacfg
from .extedit import SAVED_CONFIG, GAME_INIS

MODS = WIN64 + ('ue4ss', 'Mods')
MOD_PATTERNS = ('*/Scripts/config.lua', '*/Scripts/settings.lua', '*/config.lua', '*/settings.lua', '*/*.ini',
                '*/Scripts/*.ini', '*/config/*.lua', '*/config/*.ini')


class SettingsFile:
    def __init__(self, group, label, path, rel, kind, external):
        self.group, self.label, self.path, self.rel, self.kind, self.external = group, label, path, rel, kind, external

    def text(self):
        with open(self.path, 'rb') as fh:
            return fh.read().decode('utf-8-sig', 'replace')

    def rows(self):
        """-> [(key, value text, kind, comment)]; kind 'expr' rows are read-only."""
        t = self.text()
        if self.kind == 'ini':
            d = inicfg.IniDoc(t)
            return [('%s.%s' % (s, k), v, 'string', '') for s, k, v, _ in d.items()]
        cfg = luacfg.LuaConfig(t)
        out = []
        for path, e in cfg.entries.items():
            if e.kind == 'expr':
                shown = t[e.start:e.end]
            elif e.kind == 'nil':
                shown = 'nil'
            elif e.kind == 'bool':
                shown = 'true' if e.value else 'false'
            else:
                shown = str(e.value) if e.kind != 'number' else luacfg.to_lua(e.value)
            out.append((path, shown, e.kind, e.comment or ''))
        return out


def find_files(game):
    out = []
    ue = os.path.join(game, *WIN64, 'ue4ss', 'UE4SS-settings.ini')
    if os.path.isfile(ue):
        out.append(SettingsFile('Loader', 'UE4SS-settings.ini', ue, '/'.join(WIN64 + ('ue4ss', 'UE4SS-settings.ini')), 'ini', False))
    for name in GAME_INIS:
        p = os.path.join(game, *SAVED_CONFIG, name)
        if os.path.isfile(p):
            out.append(SettingsFile('Game', name, p, '/'.join(SAVED_CONFIG + (name,)), 'ini', True))
    mods_dir = os.path.join(game, *MODS)
    seen = set()
    for pat in MOD_PATTERNS:
        for p in sorted(glob.glob(os.path.join(mods_dir, pat))):
            relm = os.path.relpath(p, mods_dir).replace(os.sep, '/')
            if relm.lower() in seen or relm.lower().endswith(('.lua.bak', '.bak')):
                continue
            seen.add(relm.lower())
            mod, _, sub = relm.partition('/')
            out.append(SettingsFile('Mods', '%s: %s' % (mod, sub), p, '/'.join(MODS) + '/' + relm,
                                    'ini' if p.lower().endswith('.ini') else 'lua', False))
    return out


def schema_for(game, sf):
    """mod.json settings {key: {type, default, ...}} for a mod's file, if the mod ships one."""
    if sf.group != 'Mods':
        return {}
    mod = sf.rel.split('/')[5]
    p = os.path.join(game, *MODS, mod, 'mod.json')
    try:
        return (json.load(open(p, encoding='utf-8-sig')) or {}).get('settings') or {}
    except (OSError, ValueError):
        return {}


def parse_value(text, kind):
    """Text typed in the editor -> the Python value for luacfg (ini values stay strings)."""
    s = text.strip()
    if kind == 'ini':
        return text
    low = s.lower()
    if low == 'nil':
        return None
    if low in ('true', 'false'):
        return low == 'true'
    if kind == 'string':
        if len(s) >= 2 and s[0] == s[-1] and s[0] in '"\'':
            return s[1:-1]
        return text
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        pass
    if len(s) >= 2 and s[0] == s[-1] and s[0] in '"\'':
        return s[1:-1]
    if kind == 'number':
        raise ValueError('%r is not a number' % text)
    return s


def changes_from(sf, edits):
    """edits {key: new text} -> {key: typed value}, only for values that differ."""
    rows = {k: (v, kind) for k, v, kind, _ in sf.rows()}
    out = {}
    for k, new in edits.items():
        old, kind = rows[k]
        if kind == 'expr':
            raise ValueError('%s is computed in the file and cannot be edited here' % k)
        if new.strip() == old.strip():
            continue
        out[k] = parse_value(new, 'ini' if sf.kind == 'ini' else kind)
    return out


def preview(sf, changes):
    """-> (new text, unified diff)."""
    import difflib
    t = sf.text()
    new, _ = (inicfg if sf.kind == 'ini' else luacfg).set_values(t, changes)
    diff = ''.join(difflib.unified_diff(t.splitlines(True), new.splitlines(True), sf.label, sf.label + ' (new)', n=1))
    return new, diff
