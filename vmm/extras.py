# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Small things around the mods, without Qt: which mod's files win, which key does what, lists of mods to share as a code, and the copy of
the newest saves before playing."""
import base64, binascii, json, os, re, shutil, zlib

from . import checks, groups, known, saves
from .core import load_json, rel_key, save_json

# ------------------------------------------------------------------ whose file is in the game
def file_map(ses, ids):
    """{game path key: [(mod id, path)]} of these mods, in the order they are put in: the last one wins."""
    out = {}
    for i in ids:
        m = ses.modset.by_id[i]
        try:
            mapping, _ = ses.lib.mapping(m['id'], m['version'], m.get('include'), m.get('exclude'), m.get('map'))
        except OSError:
            continue
        for dst in mapping.values():
            out.setdefault(rel_key(dst), []).append((i, dst))
    return out


def files_of(ses, mod_id, ids):
    """Every file of this mod. -> [(path in the game folder, what about it, tone)]; ids: the mods that are on."""
    on = mod_id in ids
    fm = file_map(ses, [i for i in ids if i != mod_id] if not on else ids)
    if not on:                                                # what would happen: its place is the one it has in the list
        order = [m['id'] for m in ses.modset.mods if m['id'] in set(ids) | {mod_id}]
        fm = file_map(ses, order)
    name = lambda i: known.of(ses.modset.by_id[i])['name']
    out = []
    for _k, rows in sorted(fm.items()):
        mine = [p for i, p in rows if i == mod_id]
        if not mine:
            continue
        others = [i for i, _ in rows if i != mod_id]
        if not others:
            out.append((mine[0], '', None))
        elif rows[-1][0] == mod_id:
            out.append((mine[0], 'Used instead of the one from ' + ', '.join(map(name, others)), 'info'))
        else:
            out.append((mine[0], '%s wins here' % name(rows[-1][0]), 'warn'))
    return sorted(out, key=lambda r: (r[2] is None, r[0].lower()))


# ------------------------------------------------------------------ keys
def plain_key(k):
    """The bare key of 'Hold Ctrl+Q', to compare it with others: 'CTRL+Q'."""
    return re.sub(r'\s+', '', re.sub(r'^hold ', '', k.lower())).upper()


def key_map(ses, on, scan=None, places=None):
    """Which key does what. scan: the engine's look at the Mods folder; places: {mod id: folder names in the game}.
    -> [(key, [who], clash)], clash = more than one mod, or a mod and VEIN itself."""
    who, folder = {}, {f.lower(): i for i, fs in (places or {}).items() for f in fs}
    by = ses.modset.by_id if ses.modset else {}
    ignore = {k.lower(): v for k, v in ((ses.modset.raw.get('key_ignore') if ses.modset else None) or {}).items()}

    def add(key, name):
        rows = who.setdefault(plain_key(key), [key, []])
        if name not in rows[1]:
            rows[1].append(name)
    seen = set()
    for m in (scan or {}).get('mods') or []:                  # the real files say more than any list
        if not m['on']:
            continue
        i = folder.get(m['name'].lower())
        seen.add(i)
        for k in m['keys']:
            if k not in (ignore.get(m['name'].lower()) or []):
                add(groups.keys_text([k])[0] if groups.keys_text([k]) else k, known.of(by[i])['name'] if i in by else m['name'])
    for i in on:
        if i not in seen and i in by:
            for k in groups.keys_text(by[i].get('keys')):
                add(k, known.of(by[i])['name'])
    mods = {k: list(v[1]) for k, v in who.items()}
    for k, what in checks.GAME_KEYS.items():
        add(k, what)
    return sorted(((v[0], v[1], len(v[1]) > 1) for k, v in who.items()), key=lambda r: (not r[2], plain_key(r[0]) not in mods, r[0].lower()))


def free_keys(rows):
    used = {plain_key(r[0]) for r in rows}
    return groups.keys_text(k for k in checks.FREE_KEY_CANDIDATES + checks.SINGLE_KEY_CANDIDATES[1:] if k not in used)


# ------------------------------------------------------------------ a list of mods as a code
SIGN, MOST_MODS, MOST_BYTES, MOST_CODE = 'LVM1.', 400, 1 << 20, 100_000


class CodeError(ValueError):
    pass


def share_code(ses, name, ids):
    """Names, Nexus numbers and versions of these mods. Nothing else: no notes, no settings, no paths."""
    rows = []
    for i in ids:
        m = ses.modset.by_id[i]
        src = ((ses.lib.record(i, m['version']) or {}).get('source') or {}).get('nexus') or {}
        nx = m.get('nexus') or {}
        rows.append([known.of(m)['name'], nx.get('mod_id') or 0, src.get('file_id') or nx.get('file_id') or 0, known.version(m) or ''])
    raw = json.dumps({'n': name, 'm': rows}, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return SIGN + base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode().rstrip('=')


def read_code(text):
    """-> (name, [{'name', 'mod_id', 'file_id', 'version'}]). The code comes from a stranger: sizes, types and characters are checked."""
    t = re.sub(r'\s+', '', text or '')
    at = t.find(SIGN)
    body = re.match(r'[\w-]*', t[at + len(SIGN):]).group(0) if at >= 0 else ''
    if not body or len(body) > MOST_CODE:
        raise CodeError('That is not a mod list code. It starts with "%s".' % SIGN)
    try:
        z = zlib.decompressobj()
        raw = z.decompress(base64.b64decode(body + '=' * (-len(body) % 4), altchars=b'-_', validate=True), MOST_BYTES)
        if z.unconsumed_tail or not z.eof:
            raise ValueError
        d = json.loads(raw.decode('utf-8'))
        rows = [dict(zip(('name', 'mod_id', 'file_id', 'version'), r, strict=True)) for r in d['m']]
        ok = isinstance(d['n'], str) and 0 < len(rows) <= MOST_MODS and all(
            isinstance(r['name'], str) and isinstance(r['version'], str) and all(type(r[k]) is int and 0 <= r[k] < 1 << 31 for k in ('mod_id', 'file_id')) for r in rows)
    except (ValueError, KeyError, TypeError, RecursionError, zlib.error, binascii.Error):
        ok = False
    if not ok:
        raise CodeError('This code is damaged or cut off. Copy all of it and try again.')
    line = lambda s, n: ' '.join(re.sub(r'[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]', ' ', s).split())[:n]
    for r in rows:
        r['name'], r['version'] = line(r['name'], 80) or '?', line(r['version'], 30)
    return line(d['n'], 60), rows


def match(ses, rows):
    """-> (ids in the list that belong to the code, rows that are missing)."""
    ids, missing = [], []
    mods = [m for m in (ses.modset.mods if ses.modset else []) if m['status'] in ('install', 'fix')]
    for r in rows:
        if r['mod_id']:
            hits = [m for m in mods if (m.get('nexus') or {}).get('mod_id') == r['mod_id']]
            hits = [m for m in hits if known.of(m)['name'] == r['name']] or hits      # one page can hold several mods
        else:
            hits = [m for m in mods if known.of(m)['name'].lower() == r['name'].lower()]
        if hits:
            ids += [m['id'] for m in hits[:1] if m['id'] not in ids]
        else:
            missing.append(r)
    return ids, missing


# ------------------------------------------------------------------ a copy of the saves before playing
BEFORE, KEEP = 'before-play', 3


def newest_saves():
    """The newest slot and the newest autosave."""
    all_ = saves.list_saves()
    auto = [os.path.basename(p).lower().startswith('autosave_') for p in all_]
    return [p for p, a in zip(all_, auto) if not a][:1] + [p for p, a in zip(all_, auto) if a][:1]


def copy_before_play(data):
    """-> the new folder, or None if there is nothing new to copy. Only copies this function made are ever cleaned up: the newest three stay."""
    pick = newest_saves()
    idx = saves.backups(data)
    mine = [b for b in idx if b.get('label') == BEFORE]
    stamp = [[os.path.basename(p), int(os.path.getmtime(p)), os.path.getsize(p)] for p in pick]
    if not pick or mine and mine[-1].get('stamp') == stamp and os.path.isdir(os.path.join(data.savebackups, mine[-1]['folder'])):
        return None
    dest = saves.backup(data, pick, BEFORE)
    idx = load_json(os.path.join(data.savebackups, 'index.json'), []) or []
    idx[-1]['stamp'] = stamp
    mine = [b for b in idx if b.get('label') == BEFORE]
    for b in mine[:-KEEP]:
        name = b.get('folder') or ''
        if re.fullmatch(r'[\w-]+-' + BEFORE, name):           # exactly the kind of folder saves.backup makes for us
            shutil.rmtree(os.path.join(data.savebackups, name), ignore_errors=True)
            idx.remove(b)
    save_json(os.path.join(data.savebackups, 'index.json'), idx)
    return dest


# ------------------------------------------------------------------ after playing
def run_words(r):
    """The last run in one sentence. -> (words, tone)"""
    n, errs = len(r['started']), sum(r['lua_errors'].values())
    mods = '%d mod%s started' % (n, '' if n == 1 else 's') if n else 'no mods started'
    if r['outcome'] == 'crash':
        why = r['suspects'][0] if r['suspects'] else None
        return 'VEIN crashed (%s).%s' % (mods, ' First suspect: %s: %s.' % (why[0], why[1].rstrip('.')) if why else ''), 'bad'
    if r['outcome'] == 'cut-off':
        return 'VEIN stopped without closing properly (%s).' % mods, 'warn'
    if r['outcome'] != 'exit':
        return 'There is no log of a run yet.', 'none'
    if r['ue4ss_fatal'] and not r['ue4ss_up']:
        return 'VEIN closed normally, but UE4SS did not start, so most mods were off.', 'bad'
    if errs:
        worst = max(r['lua_errors'], key=r['lua_errors'].get)
        return 'VEIN closed normally. %s, with %d error line%s in the log (most from %s).' % (mods.capitalize(), errs, '' if errs == 1 else 's', worst), 'info'
    return 'VEIN closed normally. %s, no errors.' % mods.capitalize(), 'good'
