# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Every check the manager runs before a launch or after a VEIN update. -> [Finding]

Sources: the VEIN Console engine (UE4SS install/settings, Mods folder, native helper logs, old paks, pak blame from the
kept Vein logs, keys) plus the manager's own checks: Vortex leftovers, pak overlaps (pak index), capacity mods that
multiply each other, mod.json compatibility, the post-update gate, and Lua hook overlaps.
A Finding may carry a fix: a dict that fixes.py turns into a deploy plan (backup + undo like any deploy).
"""
import glob, mmap, os, re

from .core import (UE4SS_MODS, WIN64, PAK_MODS, EXE, DataRoot, Damaged, load_json, load_state, save_json, save_state, vortex_files,
                   vortex_leftovers)
from . import engine, luacfg, pakindex

LEVELS = {'error': 0, 'warn': 1, 'info': 2}
# Only keys whose base key VEIN leaves alone: the game reacts to F1/F5/F8 even with Alt or Shift held. Also never F10 (UE4SS
# console), F11 (full screen), F12 (Steam screenshot) or ALT+F4 (closes the game). UE4SS itself matches modifiers exactly.
FREE_KEY_CANDIDATES = ['F7', 'ALT+F3', 'ALT+F6', 'ALT+F7', 'ALT+F9', 'SHIFT+F2', 'SHIFT+F3', 'SHIFT+F4', 'SHIFT+F6',
                       'SHIFT+F7', 'SHIFT+F9']
# For mods that take one plain key and no CTRL/ALT/SHIFT. F2 to F4 and F9 are left out: Unreal's debug keys.
SINGLE_KEY_CANDIDATES = ['F7', 'F6', 'PAGE_DOWN', 'PAGE_UP', 'END', 'HOME']
# F5/F8: noted by several mod authors. The rest: VEIN 0.026 defaults (IMC_Default) as listed by DrBanjara's Mod Manager 1.3.0
# (mm/keys.lua, 2026-12-21); a player's own remaps are not seen.
GAME_KEYS = {'F5': 'VEIN quicksave', 'F8': 'VEIN quickload', 'F1': 'VEIN scoreboard', 'B': 'VEIN build menu', 'E': 'VEIN use',
             'F': 'VEIN flashlight', 'G': 'VEIN headlights', 'H': 'VEIN horn / take all', 'I': 'VEIN inventory',
             'J': 'VEIN journal / put all', 'K': 'VEIN emote', 'L': 'VEIN inspect', 'M': 'VEIN map', 'N': 'VEIN check ammo',
             'Q': 'VEIN shove', 'R': 'VEIN reload', 'T': 'VEIN free look', 'V': 'VEIN voice chat', 'Y': 'VEIN chat'}


class Finding:
    def __init__(self, level, id, title, detail='', fix_text='', items=None, fix=None, source='manager', mod=None):
        self.level, self.id, self.title, self.detail = level, id, title, detail
        self.fix_text, self.items, self.fix, self.source, self.mod = fix_text, items or [], fix, source, mod

    def as_dict(self):
        return {k: getattr(self, k) for k in ('level', 'id', 'title', 'detail', 'fix_text', 'items', 'fix', 'source', 'mod')}

    def __repr__(self):
        return 'Finding(%s %s: %s)' % (self.level, self.id, self.title)


def _mods_dir(game):
    return os.path.join(game, *UE4SS_MODS)


def _rel(game, path):
    return os.path.relpath(path, game).replace('\\', '/')


# ------------------------------------------------------------------ engine findings
ENGINE_FIXES = {
    'force': lambda game, f: {'action': 'ini', 'rel': 'Vein/Binaries/Win64/ue4ss/UE4SS-settings.ini',
                              'changes': {'Debug.bForceGUObjectArrayForIteration': 'true'}},
    'loadmap': lambda game, f: {'action': 'ini', 'rel': 'Vein/Binaries/Win64/ue4ss/UE4SS-settings.ini',
                                'changes': {'Hooks.HookLoadMap': '1'}},
}


def engine_findings(game, sc=None, engine_version='', planned_folders=()):
    M = engine.vein_mods()
    sc = sc or M.scan(game)
    out = []
    empty = {m['name'] for m in sc.get('mods') or [] if m['empty']}
    planned = {x.lower() for x in planned_folders}
    for lvl, title, detail, fix, items, fid in M.findings(sc, engine_version):
        if fid in ('vortex', 'keys'):
            continue                                   # the manager has its own Vortex and key checks
        if fid == 'native' and title.split(':', 1)[0] in empty:
            continue                                   # only an old log is left: the mod itself is gone
        f = Finding(lvl, fid, title, detail, fix.replace('disable it in Vortex and deploy', 'disable it'), items, source='engine')
        if fid in ENGINE_FIXES:
            f.fix = ENGINE_FIXES[fid](game, f)
        elif fid == 'override' and engine_version:
            mj, mn = engine_version.split('.')[:2]
            f.fix = {'action': 'ini', 'rel': 'Vein/Binaries/Win64/ue4ss/UE4SS-settings.ini',
                     'changes': {'EngineVersionOverride.MajorVersion': mj, 'EngineVersionOverride.MinorVersion': mn}}
        elif fid == 'leftover':
            name = title.split(': ', 1)[-1]
            f.mod = name
            if name.lower() in planned:
                f.detail += ' The mod set reinstalls %s into this folder; the logs and settings it left are kept.' % name
            else:
                f.fix = {'action': 'retire', 'paths': ['/'.join(UE4SS_MODS) + '/' + name]}
        elif fid == 'enabledtxt':
            name = title.split(':', 1)[0]
            f.fix = {'action': 'retire', 'paths': ['/'.join(UE4SS_MODS) + '/%s/enabled.txt' % name]}
            f.mod = name
        elif fid == 'pakblame':
            pak = title.split(': ', 1)[-1]
            hit = [p['rel'] for p in sc.get('paks') or [] if p['file'].lower() == pak.lower()]
            if hit:
                f.fix = {'action': 'disable-file', 'paths': ['Vein/Content/Paks/' + hit[0].replace('\\', '/')]}
            f.mod = pak
        elif fid == 'native':
            f.mod = title.split(':', 1)[0]
            f.fix = {'action': 'disable-folder', 'paths': ['/'.join(UE4SS_MODS) + '/' + f.mod]}
        out.append(f)
    return out, sc


# ------------------------------------------------------------------ keys
def mod_configs(game):
    """{mod folder: (config path, LuaConfig or None)} for every UE4SS mod with Scripts/config.lua."""
    out = {}
    for d in sorted(glob.glob(os.path.join(_mods_dir(game), '*', 'Scripts', 'config.lua'))):
        name = os.path.basename(os.path.dirname(os.path.dirname(d)))
        try:
            out[name] = (d, luacfg.LuaConfig(open(d, encoding='utf-8-sig', errors='replace').read()))
        except (OSError, ValueError):
            out[name] = (d, None)
    return out


def _norm_key(v):
    M = engine.vein_mods()
    return M._norm_key(v) if isinstance(v, str) else None


def key_findings(game, sc, key_plan=None, ignore=None):
    """ignore (the set's key_ignore): {mod folder: [keys]} that are shared on purpose or misread by the key scan."""
    ignore = ignore or {}
    keys = {}
    for m in sc.get('mods') or []:
        if m['on']:
            for k in m['keys']:
                if k in (ignore.get(m['name']) or []):
                    continue
                keys.setdefault(k, []).append(m['name'])
    used = set(keys) | set(GAME_KEYS)
    info = {m['name']: m for m in sc.get('mods') or []}
    cfgs = mod_configs(game)
    out = []
    for k, mods in sorted(keys.items()):
        if len(mods) < 2 and k not in GAME_KEYS:
            continue
        who = mods + ([GAME_KEYS[k]] if k in GAME_KEYS else [])
        keep = None
        for kp in key_plan or []:
            if kp.get('key', '').upper() == k and kp.get('keep'):
                keep = kp['keep']
        f = Finding('warn', 'keys', 'Key %s is bound by %s' % (k, ', '.join(who)),
                    'Pressing %s triggers all of them (UE4SS does not swallow keys).' % k,
                    'Rebind all but one in their config.lua.' + (' Key plan: keep it on %s.' % keep if keep else ''), items=who)
        fixes = []
        for mod in mods:
            unread = info[mod].get('unread_keys') or {}
            if k in unread.values():
                f.detail += ' %s can\'t use the key in its config.lua (it takes a single key, no CTRL, ALT or SHIFT) and falls back to %s.' % (mod, k)
            path_cfg = cfgs.get(mod)
            if not path_cfg or not path_cfg[1]:
                continue
            path, cfg = path_cfg
            for e in cfg.entries.values():
                if e.kind == 'string' and (_norm_key(e.value) == k or unread.get(e.path.split('.')[-1]) == k):
                    free = next((c for c in (SINGLE_KEY_CANDIDATES if info[mod].get('single_keys') else FREE_KEY_CANDIDATES)
                                 if c not in used), None)
                    if not free:
                        continue                       # nothing safe left to offer
                    fixes.append({'action': 'config', 'rel': _rel(game, path), 'mod': mod, 'changes': {e.path: free},
                                  'label': '%s: %s %s -> %s' % (mod, e.path, k, free), 'alt_none': True})
                    used.add(free)
        if fixes:
            f.fix = {'action': 'choose', 'options': fixes}
        out.append(f)
    return out


# ------------------------------------------------------------------ capacity
def capacity_sources(game):
    """-> {category: [(mod, factor description, multiplier or None, [(config rel, path, neutral value)])]}"""
    cfgs = mod_configs(game)
    cats = {'storage': [], 'vehicles': [], 'backpacks': [], 'carry': []}

    def num(cfg, k):
        v = cfg.get(k)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    if 'Homestead' in cfgs and cfgs['Homestead'][1] and cfgs['Homestead'][1].get('MOD_ENABLED', True) is not False:
        path, c = cfgs['Homestead']
        rel = _rel(game, path)
        for cat, mk, sizes in (('storage', 'STORAGE_MULTIPLIER', ('STORAGE_SIZE', 'CRATE_SIZE', 'WORKBENCH_SIZE')),
                               ('vehicles', 'VEHICLE_MULTIPLIER', ('VEHICLE_SIZE',)),
                               ('backpacks', 'BACKPACK_MULTIPLIER', ()), ('carry', 'CARRY_MULTIPLIER', ())):
            mult = num(c, mk)
            fixed = [s for s in sizes if num(c, s)]
            neutral = ([(rel, mk, 1)] if mult not in (None, 1) else []) + [(rel, s, None) for s in fixed]
            if (mult not in (None, 1)) or fixed:
                desc = ('x%g' % mult if mult not in (None, 1) else '') + (' + fixed sizes %s' % ', '.join(
                    '%s=%g' % (s, num(c, s)) for s in fixed) if fixed else '')
                cats[cat].append(('Homestead', desc.strip(' +'), mult if mult not in (None, 1) else None, neutral))
    if 'WeightX10' in cfgs and cfgs['WeightX10'][1]:
        path, c = cfgs['WeightX10']
        if c.get('Active', True) is not False and num(c, 'Multiplier') not in (None, 1):
            m = num(c, 'Multiplier')
            for cat in cats:
                cats[cat].append(('WeightX10', 'x%g' % m, m, [(_rel(game, path), 'Multiplier', 1)]))
    if 'ItemAndContainerModifier' in cfgs and cfgs['ItemAndContainerModifier'][1]:
        path, c = cfgs['ItemAndContainerModifier']
        for cat, k in (('vehicles', 'vehicles'), ('storage', 'containers_crafted')):
            if c.get('EnabledCategories.' + k) is True:
                v = num(c, 'CategoryDefaults.' + k)
                cats[cat].append(('ItemAndContainerModifier', 'sets MaxWeight%s' % (' to %g' % v if v else ' per item'), None,
                                  [(_rel(game, path), 'EnabledCategories.' + k, False)]))
    if 'Stronger Backpack' in cfgs and cfgs['Stronger Backpack'][1]:
        path, c = cfgs['Stronger Backpack']
        m = num(c, 'Multiplier')
        if m not in (None, 1):
            cats['backpacks'].append(('Stronger Backpack', 'x%g' % m, m, [(_rel(game, path), 'Multiplier', 1)]))
    if os.path.isdir(os.path.join(_mods_dir(game), 'VEIN_UnlimitedCarry')):
        cats['carry'].append(('VEIN_UnlimitedCarry', 'unlimited', None, []))
    if os.path.isfile(os.path.join(game, *WIN64, 'BetterStorage.asi')):
        cats['storage'].append(('BetterStorage (ASI)', 'multiplier in BetterStorage.ini', None, []))
    for p in glob.glob(os.path.join(game, *PAK_MODS, '**', 'zzz_AllContainers2T_P.pak'), recursive=True):
        cats['storage'].append(('Large Backpack pak', 'containers 2 t (pak)', None, []))
    return cats


def capacity_findings(game, owner_folder='WeightX10'):
    out = []
    for cat, srcs in capacity_sources(game).items():
        if len(srcs) < 2:
            continue
        mults = [s[2] for s in srcs if s[2]]
        prod = 1.0
        for m in mults:
            prod *= m
        names = [s[0] for s in srcs]
        owner = owner_folder if owner_folder in names else names[0]
        neutral = [n for s in srcs if s[0] != owner for n in s[3]]
        f = Finding('warn', 'capacity', '%s: %d mods change the same capacity (%s)' % (cat.capitalize(), len(srcs), ', '.join(names)),
                    ' '.join('%s %s;' % (s[0], s[1]) for s in srcs) + (' Together about x%g.' % prod if len(mults) > 1 else '') +
                    ' Each re-applies on its own sweep, so values compound or flip-flop.',
                    'Keep one capacity owner (%s) and set the others to neutral.' % owner, items=names, mod=owner)
        if neutral:
            by = {}
            for rel, path, val in neutral:
                by.setdefault(rel, {})[path] = val
            f.fix = {'action': 'multi', 'steps': [{'action': 'config', 'rel': rel, 'changes': ch} for rel, ch in by.items()],
                     'label': 'Keep %s, neutralise the others for %s' % (owner, cat)}
        out.append(f)
    return out


# ------------------------------------------------------------------ paks
def pak_findings(game, data=None):
    out = []
    base = os.path.join(game, 'Vein', 'Content', 'Paks')
    mods = sorted(glob.glob(os.path.join(base, '~mods', '**', '*.pak'), recursive=True) +
                  glob.glob(os.path.join(base, 'LogicMods', '*.pak')))
    if not mods:
        return out
    vanilla, complete = pakindex.vanilla(base, data.cache if data else None)
    if not complete:
        out.append(Finding('info', 'pak-game-list', 'Not all of the game\'s own files could be read',
                           'So a mod that replaces game files may be missing from this list.'))
    owners = {}
    for p in mods:
        try:
            info = pakindex.read_mod(p)
        except Exception as e:                       # noqa: BLE001  (a pak we can't read is reported, not fatal)
            out.append(Finding('warn', 'pak-unreadable', 'Cannot read pak index: %s' % os.path.basename(p), str(e)))
            continue
        if info.encrypted:
            out.append(Finding('info', 'pak-encrypted', 'Encrypted pak index: %s' % os.path.basename(p), 'Contents not checked.'))
            continue
        if info.nameless:
            out.append(Finding('info', 'pak-no-names', 'No file list in %s.utoc' % os.path.splitext(os.path.basename(p))[0],
                               'So we can\'t see which game files it replaces.', mod=os.path.basename(p)))
        assets = info.assets()
        core = [a for a in assets if a.lower() in vanilla]
        for a in assets:
            owners.setdefault(a.lower(), []).append(os.path.basename(p))
        if not os.path.isfile(os.path.splitext(p)[0] + '.utoc'):
            out.append(Finding('warn', 'pak-old-format', '%s does nothing in this version of VEIN' % os.path.basename(p),
                               'VEIN 0.026 only loads mods that come as three files: .pak, .utoc and .ucas. This one is a single .pak from an '
                               'older version, and the game skips it.%s' % (' It was made to replace %d game file(s).' % len(core) if core else ''),
                               'Look for an update or another mod that does the same; this one can go.',
                               items=core[:12], fix={'action': 'disable-file', 'paths': [_rel(game, p)]}, mod=os.path.basename(p)))
        elif info.version < 11 and core:
            out.append(Finding('warn', 'pak-old-format', '%s: pak v%d replaces %d game asset(s)' % (os.path.basename(p), info.version, len(core)),
                               'VEIN\'s own paks have been v11 or newer since 0.025. A v%d pak was cooked with an older engine; replaced game assets '
                               'from it often crash the game while loading.' % info.version, 'Look for an update; remove it if the game crashes.',
                               items=core[:12], fix={'action': 'disable-file', 'paths': [_rel(game, p)]}, mod=os.path.basename(p)))
        elif core:
            out.append(Finding('info', 'pak-replaces', '%s replaces %d game asset(s)' % (os.path.basename(p), len(core)),
                               'Replaced assets must match this game build; check after every VEIN update.', items=core[:12],
                               mod=os.path.basename(p)))
    clash = {a: o for a, o in owners.items() if len(set(o)) > 1}
    if clash:
        pairs = {}
        for a, o in clash.items():
            pairs.setdefault(tuple(sorted(set(o))), []).append(a)
        for (paks), assets in sorted(pairs.items()):
            out.append(Finding('warn', 'pak-overlap', '%d asset(s) in more than one mod pak: %s' % (len(assets), ', '.join(paks)),
                               'Only the pak that loads last (alphabetical order, z last) takes effect for these assets; the other '
                               'mod is partly or wholly overridden.', 'Keep one of them.', items=sorted(assets)[:15],
                               fix={'action': 'choose', 'options': [{'action': 'disable-file', 'label': 'Disable %s' % pk,
                                                                     'paths': [_rel(game, next(x for x in mods if os.path.basename(x) == pk))]}
                                                                    for pk in paks]}))
    return out


# ------------------------------------------------------------------ mod.json
def parse_version(v):
    """'0.025h3' -> (0, 25, 3); '0.024' -> (0, 24, 0); '1.0.2' -> (1, 0, 2)."""
    nums = [int(x) for x in re.findall(r'\d+', v or '')]
    return tuple((nums + [0, 0, 0])[:3])


def version_ok(spec, have):
    spec = (spec or '').strip()
    for part in spec.split(','):
        part = part.strip()
        m = re.match(r'^(>=|<=|>|<|==|=)?\s*(.+)$', part)
        if not m or not part:
            continue
        op, v = m.group(1) or '>=', parse_version(m.group(2))
        h = parse_version(have)
        if not {'>=': h >= v, '<=': h <= v, '>': h > v, '<': h < v, '==': h == v, '=': h == v}[op]:
            return False
    return True


class ExeStrings:
    """Does the game exe know this class / function name? (ASCII or UTF-16, mmap search, cached per exe.)"""
    def __init__(self, exe):
        self.exe, self.cache = exe, {}

    def has(self, name):
        if name in self.cache:
            return self.cache[name]
        try:
            with open(self.exe, 'rb') as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as m:
                hit = m.find(name.encode()) >= 0 or m.find(name.encode('utf-16-le')) >= 0
        except (OSError, ValueError):
            hit = True                                   # can't tell: don't claim it is gone
        self.cache[name] = hit
        return hit


def requirement_names(req):
    """'/Script/Vein.FurnitureComponent' -> ['FurnitureComponent']; 'ItemComponent:Split' -> ['ItemComponent', 'Split']."""
    tail = req.rsplit('.', 1)[-1]
    return [x for x in re.split(r'[:]', tail) if x]


def modjson_findings(game, game_version, exe_strings=None):
    out = []
    exe_strings = exe_strings or ExeStrings(os.path.join(game, *WIN64, EXE))
    roots = [_mods_dir(game), os.path.join(game, 'Vein', 'Mods')]
    for root in roots:
        for mj in sorted(glob.glob(os.path.join(root, '*', 'mod.json'))):
            d = load_json(mj, None)
            folder = os.path.basename(os.path.dirname(mj))
            if not isinstance(d, dict):
                out.append(Finding('warn', 'modjson-bad', '%s: mod.json is not valid JSON' % folder, mod=folder))
                continue
            name = d.get('name') or folder
            if d.get('vein') and game_version and not version_ok(d['vein'], game_version):
                out.append(Finding('error', 'modjson-version', '%s %s needs VEIN %s (this is %s)' % (name, d.get('version', ''), d['vein'], game_version),
                                   'Its mod.json says it does not support this game version.', 'Update the mod or turn it off.',
                                   fix={'action': 'disable-folder', 'paths': [_rel(game, os.path.dirname(mj))]}, mod=folder))
            missing = [r for r in d.get('requires_game') or [] if not all(exe_strings.has(n) for n in requirement_names(r))]
            if missing:
                out.append(Finding('error', 'modjson-requires', '%s needs %s (gone in this version)' % (name, ', '.join(missing)),
                                   'The game exe no longer has what the mod hooks into.', 'Wait for an update; turned off is safest.',
                                   items=missing, fix={'action': 'disable-folder', 'paths': [_rel(game, os.path.dirname(mj))]}, mod=folder))
            tested = d.get('tested_with') or []
            if tested and game_version and game_version not in tested:
                out.append(Finding('info', 'modjson-untested', '%s was tested with %s, not %s' % (name, ', '.join(tested), game_version),
                                   mod=folder))
    return out


# ------------------------------------------------------------------ post-update gate
def unknown_mods(game, ledger):
    """Mod folders in the game while this data folder has no record of any mod: the wrong data folder, or another manager's."""
    root = os.path.join(game, *WIN64, 'ue4ss', 'Mods')
    if ledger.files or not os.path.isdir(root):
        return []
    return sorted(d for d in os.listdir(root) if os.path.isfile(os.path.join(root, d, 'enabled.txt')))


def fingerprint(game):
    M = engine.vein_mods()
    stamp, size = M.pe_stamp(os.path.join(game, *WIN64, EXE))
    build = None
    try:
        build = (engine.console_paths().steam_app_manifest('1857950') or {}).get('buildid')
    except Exception:                                     # noqa: BLE001
        pass
    return {'exe_stamp': '0x%08X' % stamp if stamp else None, 'exe_size': '0x%X' % size if size else None, 'build': build}


def has_native(ledger, m):
    """Does this installed mod bring a DLL or ASI? 'mixed' alone does not say: it can be Lua plus a pak."""
    if m.get('kind') != 'mixed':
        return m.get('kind') in ('cpp', 'asi')
    return any(f['mod'] == m['id'] and f['rel'].lower().endswith(('.dll', '.asi')) for f in ledger.files.values())


def clean_run_since(game, when):
    """Did VEIN reach a world and exit normally, with UE4SS up, after this time? (Used to end the after-update warnings.)"""
    from . import runreport
    logs = (os.path.join(game, *WIN64, 'ue4ss', 'UE4SS.log'), os.path.join(game, 'Vein', 'Saved', 'Logs', 'Vein.log'))
    if not all(os.path.isfile(p) and os.path.getmtime(p) > when for p in logs):
        return False
    r = runreport.last_run(game)
    return bool(r['ue4ss_up'] and r['outcome'] == 'exit' and 'ingame' in r['reached'] and not r['crash'])


def update_findings(game, data, modset=None, ledger=None, remember=True):
    """After a VEIN update: say so, and flag C++ mods and paks, until a clean run on the new exe. Installed mods that are
    built for another exe, or known not to work on this one, are reported for as long as that is so."""
    st = load_state(data)
    fp = fingerprint(game)
    last = st.get('game_fingerprint')
    pending = st.get('game_update')                     # {'from': fingerprint, 'to': exe stamp} until a clean run
    stamp = fp['exe_stamp']
    if last and stamp and last.get('exe_stamp') != stamp:
        pending = {'from': last, 'to': stamp}
    elif pending and pending.get('to') == stamp and clean_run_since(game, os.path.getmtime(os.path.join(game, *WIN64, EXE))):
        pending = None
    out = []
    if pending and stamp:
        old = pending.get('from') or {}
        out.append(Finding('warn', 'game-updated', 'VEIN was updated (exe %s -> %s, build %s -> %s)'
                           % (old.get('exe_stamp'), stamp, old.get('build'), fp['build']),
                           'Mods with native code or replaced assets are the ones that break on an update. This stays here until '
                           'one clean run into a world on the new version. Try a test save first.'))
    if modset and stamp and modset.game.get('builds') and not modset.build_info(stamp):
        out.append(Finding('warn', 'game-unknown', 'The mod data does not cover this VEIN build yet (%s)' % (fp['build'] or stamp),
                           'The newest build it knows is %s. Mods show as "not checked" until the data is updated.'
                           % modset.game['builds'][0].get('name')))
    if modset and ledger:
        for mid in sorted(ledger.mods()):
            m = modset.by_id.get(mid)
            if not m:
                continue
            state, why = modset.compat(m, stamp)
            if state == 'off':
                out.append(Finding('error', 'update-pinned', '%s does not work on this VEIN build: off until updated' % m['name'],
                                   why, 'Turn it off, or leave it if the text above says it is harmless; update it when a new '
                                   'version arrives.', fix={'action': 'disable', 'mods': [mid]}, mod=mid))
            elif pending and has_native(ledger, m):
                out.append(Finding('warn', 'update-native', '%s has native code: check it after this update' % m['name'],
                                   'C++/ASI mods can crash at start-up after a game update.', 'Launch once; if it crashes, '
                                   'turn it off.', fix={'action': 'disable', 'mods': [mid]}, mod=mid))
            elif pending and m.get('kind') in ('pak', 'mixed'):
                out.append(Finding('warn', 'update-pak', '%s replaces game assets: watch the next launch' % m['name'],
                                   mod=mid, fix={'action': 'disable', 'mods': [mid]}))
    if remember and stamp:
        st['game_fingerprint'] = fp
        st.pop('game_update', None)
        if pending:
            st['game_update'] = pending
        try:
            save_state(data, st)
        except (Damaged, OSError):
            pass                                        # a damaged state file is reported at start and never saved over
    return out, fp


# ------------------------------------------------------------------ Lua hooks
HOOK_RE = re.compile(r'(?:RegisterHook|NotifyOnNewObject|RegisterCustomEvent)\s*\(\s*["\']([^"\']+)["\']')


def hook_findings(game, sc):
    hooks = {}
    for m in sc.get('mods') or []:
        if not (m['on'] and m['kind'] == 'Lua'):
            continue
        for f in glob.glob(os.path.join(_mods_dir(game), m['name'], 'Scripts', '**', '*.lua'), recursive=True)[:200]:
            try:
                t = open(f, encoding='utf-8', errors='replace').read()
            except OSError:
                continue
            for h in HOOK_RE.findall(t):
                hooks.setdefault(h, set()).add(m['name'])
    shared = {h: sorted(ms) for h, ms in hooks.items() if len(ms) > 1 and not h.endswith(('ReceiveBeginPlay', 'Tick'))}
    if not shared:
        return []
    return [Finding('info', 'hooks', '%d game function(s) hooked by more than one Lua mod' % len(shared),
                    'Usually fine; if two mods change the same thing there, the last one wins. Worth knowing when one of '
                    'them misbehaves.', items=['%s: %s' % (h.rsplit(':', 1)[-1], ', '.join(ms)) for h, ms in sorted(shared.items())][:20])]


# ------------------------------------------------------------------ all
def vortex_findings(game):
    out = []
    v = vortex_files(game)
    if v:
        out.append(Finding('error', 'vortex-deployed', 'Vortex still has VEIN deployed', 'The manager will not deploy until '
                           'VEIN is purged in Vortex.', 'Vortex > VEIN > Purge.', items=v[:5]))
    left = vortex_leftovers(game)
    if left:
        out.append(Finding('info', 'vortex-leftovers', '%d leftover Vortex marker file(s)' % len(left),
                           'A purge leaves __folder_managed_by_vortex files behind. Harmless.', 'Remove them (backed up).',
                           items=[_rel(game, x) for x in left][:10], fix={'action': 'retire', 'paths': [_rel(game, x) for x in left]}))
    return out


def planned_folders(modset, lib):
    """UE4SS mod folder names the set's installable mods deploy (from the library mapping, when imported)."""
    out = set()
    for m in modset.installable() if modset else []:
        if not lib.has(m['id'], m['version']):
            continue
        mapping, _ = lib.mapping(m['id'], m['version'], m.get('include'), m.get('exclude'), m.get('map'))
        for dst in mapping.values():
            parts = dst.split('/')
            if len(parts) > 6 and parts[3].lower() == 'ue4ss' and parts[4].lower() == 'mods':
                out.add(parts[5])
    return out


def exe_version(path):
    """File version in a Windows exe's version resource -> (major, minor, patch) or None."""
    if os.name != 'nt' or not os.path.isfile(path):
        return None
    import ctypes, struct
    from ctypes import wintypes as w
    v = ctypes.WinDLL('version')
    v.GetFileVersionInfoSizeW.argtypes, v.GetFileVersionInfoSizeW.restype = [w.LPCWSTR, ctypes.POINTER(w.DWORD)], w.DWORD
    v.GetFileVersionInfoW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID]
    v.VerQueryValueW.argtypes = [w.LPCVOID, w.LPCWSTR, ctypes.POINTER(w.LPVOID), ctypes.POINTER(w.UINT)]
    n = v.GetFileVersionInfoSizeW(path, None)
    buf = ctypes.create_string_buffer(n or 1)
    ptr, size = w.LPVOID(), w.UINT()
    if not n or not v.GetFileVersionInfoW(path, 0, n, buf) or not v.VerQueryValueW(buf, '\\', ctypes.byref(ptr), ctypes.byref(size)) \
            or size.value < 16:
        return None
    ms, ls = struct.unpack_from('<II', ctypes.string_at(ptr, size.value), 8)
    return ms >> 16, ms & 0xFFFF, ls >> 16


def game_engine(game, modset=None):
    """The game's Unreal version ("5.8"): from the exe itself, else what the set was made for, else None (the UE4SS
    override check is then skipped; a guess would offer a "fix" that breaks UE4SS)."""
    v = exe_version(os.path.join(game, *WIN64, EXE))
    if v and v[0] in (4, 5, 6):                      # a studio may put its own version number there
        return '%d.%d' % v[:2]
    return modset.game.get('engine') if modset else None


def run_all(game, data, modset=None, ledger=None, game_version=None, engine_version=None, remember=True, lib=None):
    engine_version = engine_version or game_engine(game, modset)
    if not game_version and modset:
        game_version = modset.game.get('version')
    F = []
    F += vortex_findings(game)
    eng, sc = engine_findings(game, engine_version=engine_version,
                              planned_folders=planned_folders(modset, lib) if lib else ())
    F += eng
    F += key_findings(game, sc, modset.key_plan if modset else None, modset.raw.get('key_ignore') if modset else None)
    F += capacity_findings(game, 'WeightX10')
    F += pak_findings(game, data)
    F += modjson_findings(game, game_version)
    F += update_findings(game, data, modset, ledger, remember=remember)[0]
    F += hook_findings(game, sc)
    F.sort(key=lambda f: (LEVELS.get(f.level, 3), f.id))
    return F, sc
