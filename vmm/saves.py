# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""VEIN saves (%LOCALAPPDATA%\Vein\Saved\SaveGames\*.vns): read-only inspector, health checks and backups.

Format, as read from real saves (version 8: game 0.025, version 10: game 0.026):
  'VEINSAVE' u32 version, FString slot name, int64 FDateTime ticks (local time of the PC that saved), u8 flag, FString map, u32 version again,
  version 10 only: 16-byte guid, u32 class count, class-path FStrings, u32 record count, records (actors/components with UE 5.4+ tagged properties),
  ... and at the very end the world settings: u32 count, count x (FString cvar, float32), then u32 0.
Nothing here writes to the save folder; backups are copies into the manager's data folder.
"""
import datetime, glob, os, re, shutil, struct

from .core import file_stamp, load_json, save_json

MAGIC = b'VEINSAVE'
KNOWN_VERSIONS = {8, 10}
ONLY_OWN_FOLDER = 'Objects from mods are only recognized here if the mod keeps them in a "Mods" folder.'
NOT_NOW = 'Classes the game doesn\'t have now (from a mod, or an update moved or removed them)'
TICKS_EPOCH = datetime.datetime(1, 1, 1)


def save_dir():
    return os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Vein', 'Saved', 'SaveGames')


class SaveError(Exception):
    pass


class _R:
    def __init__(self, b, o=0):
        self.b, self.o = b, o

    def u8(self):
        v = self.b[self.o]
        self.o += 1
        return v

    def u32(self):
        v = struct.unpack_from('<I', self.b, self.o)[0]
        self.o += 4
        return v

    def i64(self):
        v = struct.unpack_from('<q', self.b, self.o)[0]
        self.o += 8
        return v

    def fstr(self, limit=4096):
        n = struct.unpack_from('<i', self.b, self.o)[0]
        self.o += 4
        if n == 0:
            return ''
        if n < 0:
            n = -n
            if n > limit:
                raise SaveError('bad string length at %#x' % (self.o - 4))
            s = self.b[self.o:self.o + 2 * n].decode('utf-16-le', 'replace')
            self.o += 2 * n
        else:
            if n > limit:
                raise SaveError('bad string length at %#x' % (self.o - 4))
            s = self.b[self.o:self.o + n].decode('utf-8', 'replace')
            self.o += n
        return s.rstrip('\0')


class SaveInfo:
    def __init__(self, path):
        self.path = path
        self.size = os.path.getsize(path)
        self.mtime = os.path.getmtime(path)
        self.version = None
        self.name = self.map = ''
        self.saved = None
        self.flag = None
        self.classes = []
        self.records = None
        self.settings = {}
        self.problems = []

    @property
    def is_autosave(self):
        return os.path.basename(self.path).lower().startswith('autosave_')

    def as_dict(self):
        return {'file': os.path.basename(self.path), 'size': self.size, 'version': self.version, 'name': self.name,
                'map': self.map, 'saved': self.saved.isoformat() if self.saved else None,
                'classes': len(self.classes), 'records': self.records, 'settings': self.settings, 'problems': self.problems}


def read(path, header_bytes=4 << 20, tail_bytes=256 << 10):
    """Header, class table, record count and world settings. Reads only the start and end of the file."""
    info = SaveInfo(path)
    with open(path, 'rb') as fh:
        head = fh.read(header_bytes)
        fh.seek(max(0, info.size - tail_bytes))
        tail = fh.read()
    if not head.startswith(MAGIC):
        info.problems.append('not a VEIN save (no VEINSAVE header)')
        return info
    r = _R(head, len(MAGIC))
    try:
        info.version = r.u32()
        info.name = r.fstr()
        ticks = r.i64()
        try:
            info.saved = TICKS_EPOCH + datetime.timedelta(microseconds=ticks // 10)
        except OverflowError:
            info.problems.append('save time unreadable')
        info.flag = r.u8()
        info.map = r.fstr()
        if info.version in KNOWN_VERSIONS:                    # what follows in a format we don't know is anybody's guess
            again = r.u32()
            if again != info.version:
                raise SaveError('it names two formats, %d and %d' % (info.version, again))
            if info.version >= 10:
                r.o += 16                                     # a guid
            n = r.u32()
            if n > 100000:
                raise SaveError('class count %d is not plausible' % n)
            info.classes = [r.fstr() for _ in range(n)]
            info.records = r.u32()
    except (SaveError, struct.error, IndexError) as e:
        if info.version is None or info.version in KNOWN_VERSIONS:
            info.problems.append('header damaged: %s' % e)
    new = info.version is not None and info.version not in KNOWN_VERSIONS
    if new:
        info.problems.append('save format version %d is new to this manager, so it was not checked' % info.version)
    info.settings = world_settings(tail)
    if not info.settings and not new:
        info.problems.append('world settings block not found at the end (file cut short?)')
    return info


_CVAR = re.compile(rb'([\x05-\x7f])\x00\x00\x00([A-Za-z][\w.]{2,125})\x00', re.S)


def world_settings(tail):
    """Find 'u32 count, count x (FString, float32)' that ends 4 bytes before the end of the file."""
    end = len(tail) - 4
    # walk candidate strings; keep the chain of back-to-back (FString, f32) pairs that reaches `end`
    pairs = {}
    for m in _CVAR.finditer(tail):
        if m.group(1)[0] != len(m.group(2)) + 1:
            continue
        nxt = m.end() + 4
        if nxt <= len(tail):
            pairs[m.start()] = (m.group(2).decode('ascii', 'replace'), struct.unpack_from('<f', tail, m.end())[0], nxt)
    if not pairs:
        return {}
    by_end = {v[2]: k for k, v in pairs.items()}
    chain = []
    pos = end
    while pos in by_end:
        start = by_end[pos]
        chain.append(pairs[start])
        pos = start
    if not chain or pos < 4:
        return {}
    count = struct.unpack_from('<I', tail, pos - 4)[0]
    if count != len(chain):
        return {}
    return {name: (round(v, 6) if v != int(v) else int(v)) for name, v, _ in reversed(chain)}


def list_saves(folder=None):
    folder = folder or save_dir()
    return sorted(glob.glob(os.path.join(folder, '*.vns')), key=os.path.getmtime, reverse=True)


def mod_classes(info, vanilla_assets=None):
    """Class paths in the save that are not the game's own: /Game/Mods/..., or /Game assets missing from the vanilla
    pak index (pass a set of lowercased 'Vein/Content/...' asset paths without extension; None = not known, then only the first kind is found)."""
    out = []
    for c in info.classes:
        path = c.split('.')[0]
        if path.startswith('/Script/'):
            if not path.startswith(('/Script/Vein', '/Script/Engine', '/Script/CoreUObject')) and '/Script/' in path:
                out.append(c)
            continue
        if path.startswith('/Game/Mods/') or '/Mods/' in path:
            out.append(c)
        elif vanilla_assets is not None and path.startswith('/Game/'):
            asset = ('Vein/Content/' + path[len('/Game/'):]).lower()
            if asset not in vanilla_assets:
                out.append(c)
    return out


def game_format(index):
    """The save format of the installed game, from pakindex.vanilla's index: 10 since its assets are in .utoc/.ucas containers (0.026), else 8."""
    return 10 if any(f.lower().endswith('.utoc') for f in index.values()) else 8


def missing_classes(info, vanilla_assets=None, current=max(KNOWN_VERSIONS)):
    """-> (from mods, maybe from mods). A save in an older format than the game's current one is from before a big update, so a class the game doesn't
    have now may also be one that the update moved or removed."""
    all_ = mod_classes(info, vanilla_assets)
    if info.version is None or info.version >= current:
        return all_, []
    sure = mod_classes(info)
    return sure, [c for c in all_ if c not in sure]


def health(folder=None, vanilla_assets=None, limit=None, current=max(KNOWN_VERSIONS)):
    """-> list of (level, title, detail) for the save folder."""
    folder = folder or save_dir()
    out = []
    files = list_saves(folder)
    if not files:
        return [('info', 'No saves found', folder)]
    infos = []
    for p in files[:limit] if limit else files:
        try:
            infos.append(read(p))
        except OSError as e:
            out.append(('warn', 'Could not read %s' % os.path.basename(p), str(e)))
    for i in infos:
        for pr in i.problems:
            out.append(('error' if 'damaged' in pr or 'not a VEIN' in pr or 'cut short' in pr else 'warn',
                        '%s: %s' % (os.path.basename(i.path), pr), ''))
        mc, gone = missing_classes(i, vanilla_assets, current)
        if gone:
            out.append(('info', '%s (older save) has %d class(es) the game doesn\'t have now' % (os.path.basename(i.path), len(gone)),
                        'From a mod, or an update moved or removed them:\n  ' + '\n  '.join(gone[:12])))
        if mc:
            out.append(('warn', '%s uses %d class(es) from mods' % (os.path.basename(i.path), len(mc)),
                        'If the mod that adds them is removed, these objects are lost when the save loads:\n  ' +
                        '\n  '.join(mc[:12])))
    # sudden shrink between a slot and the autosave before it
    autos = sorted([i for i in infos if i.is_autosave], key=lambda i: i.mtime)
    for a, b in zip(autos, autos[1:]):
        if a.size and b.size < a.size * 0.8:
            out.append(('warn', '%s is %d%% smaller than the autosave before it' % (os.path.basename(b.path),
                                                                                  100 - 100 * b.size // a.size),
                        'A big drop can mean lost objects (a removed mod, a failed load). Compare before overwriting.'))
    if vanilla_assets is None:
        out.append(('info', ONLY_OWN_FOLDER, ''))
    total = sum(os.path.getsize(p) for p in files)
    out.append(('info', '%d save file(s), %.0f MB' % (len(files), total / 1048576),
                'Steam Cloud is on for this folder.' if os.path.isfile(os.path.join(folder, 'steam_autocloud.vdf')) else ''))
    return out


def backup(data, paths, label=''):
    """Copy saves into data/savebackups/<stamp>/ (the save folder is only read). -> backup folder."""
    stamp, n = file_stamp(), 1
    while True:                                               # every copy gets a folder of its own, also two in one second
        dest = os.path.join(data.savebackups, stamp + ('-%d' % n if n > 1 else '') + ('-' + re.sub(r'[^\w.-]+', '_', label) if label else ''))
        try:
            os.makedirs(dest)
            break
        except FileExistsError:
            n += 1
    for p in paths:
        shutil.copy2(p, os.path.join(dest, os.path.basename(p)))
    idx = load_json(os.path.join(data.savebackups, 'index.json'), []) or []
    idx.append({'folder': os.path.basename(dest), 'files': [os.path.basename(p) for p in paths], 'label': label})
    save_json(os.path.join(data.savebackups, 'index.json'), idx)
    return dest


def backups(data):
    return load_json(os.path.join(data.savebackups, 'index.json'), []) or []
