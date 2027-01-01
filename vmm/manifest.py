# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Curated mod sets (JSON) and turning an enabled set into deploy targets.

A set file:
  {"schema": 1, "name": ..., "game": {"build", "exe_stamp", "engine"}, "capacity_owner": <mod id>,
   "mods": [ {id, name, version, status: install|fix|needs-fix|skip, batch, kind, nexus: {mod_id}, archive,
              include: [globs], exclude: [globs], map: {src: game_rel}, config: {src_file: {path: value}},
              patches: [{file, find, replace, why}], tags, keys, notes} ],
   "retire": [ {path, why, batch} ], "key_plan": [...], "skip": [...],
   "compat": { <exe_stamp>: {"tested": [id@version], "checked": [id@version], "off": {id@version: why},
                             "files": {"<nexus mod>-<nexus file>": "tested" | ["off", why]}} } }
game.builds lists the VEIN builds the set knows: [{name, build, exe_stamp, date}]. compat says how each mod stands on each
build: tested = played on it, checked = its files were compared with that build but it was not played, off = known not to work.
config / patch file names are archive-relative (as in the library). Patches must match exactly once, or the build fails:
a mod update that moved the code is caught instead of shipped half-patched.
"""
import fnmatch, glob, json, os, re

from .core import load_json, norm_rel, rel_key, unsafe_reason
from .deploy import Target
from . import inicfg, luacfg

VALID_STATUS = {'install', 'fix', 'needs-fix', 'skip'}
UE4SS_MOD_RE = re.compile(r'^(vein/binaries/win64/ue4ss/mods/[^/]+)/(scripts/main\.lua|dlls/main\.dll)$')


class ManifestError(Exception):
    pass


def _path_error(rel):
    """What is wrong with a game path in a set file, or ''. Stricter than norm_rel: a set author writes paths as they are."""
    if isinstance(rel, str) and rel.replace('\\', '/').startswith('/'):
        return 'starts with a slash (write it relative to the game folder)'
    why = unsafe_reason(rel)
    return 'not a path inside the game folder: %s' % why if why else ''


class ModSet:
    def __init__(self, data, path=None):
        self.raw, self.path = data, path
        self.name = data.get('name', os.path.basename(path or 'set'))
        self.game = data.get('game', {})
        self.mods = data.get('mods', [])
        self.by_id = {m['id']: m for m in self.mods}
        self.retire = data.get('retire', [])
        self.key_plan = data.get('key_plan', [])
        self.capacity_owner = data.get('capacity_owner')
        self.compat_data = {k.upper(): v for k, v in (data.get('compat') or {}).items()}

    @classmethod
    def load(cls, path):
        d = load_json(path)
        if d is None:
            raise ManifestError('cannot read %s' % path)
        s = cls(d, path)
        errs = s.validate()
        if errs:
            raise ManifestError('%s: %s' % (os.path.basename(path), '; '.join(errs)))
        return s

    def build_info(self, stamp):
        """The set's entry for this VEIN exe ({name, build, exe_stamp, date}), or None if the set does not know it."""
        return next((b for b in self.game.get('builds') or [] if b.get('exe_stamp', '').upper() == (stamp or '').upper()), None)

    def compat(self, mod, stamp):
        """How this version of a mod stands on this exe -> ('tested'|'checked'|'off'|'', why)."""
        d = self.compat_data.get((stamp or '').upper()) or {}
        key = '%s@%s' % (mod.get('id'), mod.get('version'))
        if key in (d.get('off') or {}):
            return 'off', d['off'][key]
        for state in ('tested', 'checked'):
            if key in (d.get(state) or []):
                return state, ''
        nx = mod.get('nexus') or {}
        state, why = self.file_compat(nx.get('mod_id'), nx.get('file_id'), stamp)
        if state:
            return state, why
        pin = mod.get('pinned_build')
        if pin and stamp and pin.upper() != stamp.upper():
            return 'off', 'Built for another VEIN exe (%s).' % pin
        return '', ''

    def file_compat(self, mod_id, file_id, stamp):
        """The same for a Nexus file, whether or not it is in the list. -> (state or '', why)"""
        d = (self.compat_data.get((stamp or '').upper()) or {}).get('files') or {}
        r = d.get('%s-%s' % (mod_id, file_id)) or ''
        return (r, '') if isinstance(r, str) else (r[0], r[1])

    def validate(self):
        errs = []
        if self.raw.get('schema') != 1:
            errs.append('schema must be 1')
        seen = set()
        for m in self.mods:
            for k in ('id', 'name', 'version', 'status'):
                if not m.get(k):
                    errs.append('%s: missing %s' % (m.get('id', '?'), k))
            if m.get('id') in seen:
                errs.append('duplicate id %s' % m['id'])
            seen.add(m.get('id'))
            if m.get('status') not in VALID_STATUS:
                errs.append('%s: bad status %r' % (m.get('id'), m.get('status')))
            if m.get('status') in ('install', 'fix') and not isinstance(m.get('batch'), int):
                errs.append('%s: install/fix needs an integer batch' % m.get('id'))
            for p in m.get('patches', []):
                if not all(p.get(k) for k in ('file', 'find')) or 'replace' not in p:
                    errs.append('%s: patch needs file, find, replace' % m.get('id'))
            for r in m.get('requires', []):
                if r not in self.by_id:
                    errs.append('%s requires unknown %s' % (m.get('id'), r))
            mp = m.get('map') or {}
            if not isinstance(mp, dict):
                errs.append('%s: map must be {archive file: game path}' % m.get('id'))
                mp = {}
            for src, dst in mp.items():
                why = _path_error(dst)
                if why or not isinstance(src, str):
                    errs.append('%s: map %r -> %r: %s' % (m.get('id'), src, dst, why or 'the archive file must be text'))
        for r in self.retire:
            path = r.get('path') if isinstance(r, dict) else None
            why = _path_error(path) if isinstance(r, dict) else 'must be {path, why, batch}'
            if why:
                errs.append('retire %r: %s' % (path if isinstance(r, dict) else r, why))
        for stamp, d in self.compat_data.items():
            for key in list(d.get('tested') or []) + list(d.get('checked') or []) + list(d.get('off') or {}):
                if '@' not in key:
                    errs.append('compat %s: %r should be id@version' % (stamp, key))
        return errs

    def installable(self):
        return [m for m in self.mods if m.get('status') in ('install', 'fix')]

    def batches(self):
        return sorted({m['batch'] for m in self.installable() if not m.get('user')})

    def ids_through(self, batch):
        return [m['id'] for m in self.installable() if m['batch'] <= batch and not m.get('user')]

    def retire_through(self, batch):
        return [r['path'] for r in self.retire if r.get('batch', 1) <= batch]

    def find_archive(self, mod, dirs):
        pat = mod.get('archive')
        if not pat:
            return None
        for d in dirs:
            hits = sorted(glob.glob(os.path.join(d, glob.escape(pat)))) or sorted(
                f for f in glob.glob(os.path.join(d, '*')) if fnmatch.fnmatch(os.path.basename(f), pat))
            if hits:
                return hits[0]
        return None


def build_targets(modset, ids, library, overlays=None):
    """-> ([Target], [note]). overlays: {mod_id: {src_file: {path: value}}} = the user's own settings (win over the set)."""
    targets, notes = [], []
    overlays = overlays or {}
    for mid in ids:
        m = modset.by_id[mid]
        files_dir = library.files_dir(m['id'], m['version'])
        if not os.path.isdir(files_dir):
            raise ManifestError('%s %s is not in the library: import its archive first' % (m['id'], m['version']))
        mapping, unmapped = library.mapping(m['id'], m['version'], m.get('include'), m.get('exclude'), m.get('map'))
        if not mapping:
            raise ManifestError('%s: no files map to the game (check include/exclude)' % m['id'])
        edits = {}
        for p in m.get('patches', []):
            edits.setdefault(p['file'].lower(), []).append(('patch', p))
        cfg = {}
        for f, vals in (m.get('config') or {}).items():
            cfg.setdefault(f.lower(), {}).update(vals)
        for f, vals in (overlays.get(mid) or {}).items():
            cfg.setdefault(f.lower(), {}).update(vals)
        used = set()
        for src, dst in sorted(mapping.items()):
            p = os.path.join(files_dir, *src.split('/'))
            low = src.lower()
            if low in edits or low in cfg:
                data = open(p, 'rb').read()
                text = data.decode('utf-8-sig' if data.startswith(b'\xef\xbb\xbf') else 'utf-8')
                bom = data.startswith(b'\xef\xbb\xbf')
                why = []
                for _, patch in edits.get(low, []):
                    n = text.count(patch['find'])
                    if n != 1:
                        raise ManifestError('%s: patch for %s matches %d times (expected 1): %r'
                                            % (mid, src, n, patch['find'][:60]))
                    text = text.replace(patch['find'], patch['replace'])
                    why.append(patch.get('why', 'patch'))
                if low in cfg:
                    text, old = (inicfg if low.endswith('.ini') else luacfg).set_values(text, cfg[low])
                    why.append('settings: ' + ', '.join('%s %r->%r' % (k, old[k], v) for k, v in cfg[low].items() if old[k] != v))
                out = (b'\xef\xbb\xbf' if bom else b'') + text.encode('utf-8')
                targets.append(Target(dst, mid, data=out, note='; '.join(why), origin=(m['version'], src)))
                used.add(low)
            else:
                targets.append(Target(dst, mid, src=p, origin=(m['version'], src)))
        missing = (set(edits) | set(cfg)) - used
        if missing:
            raise ManifestError('%s: config/patch file not in the deployed files: %s' % (mid, ', '.join(sorted(missing))))
        # UE4SS needs enabled.txt (or a mods.txt line) to start a mod; the manager never edits mods.txt for its mods
        have = {rel_key(t.rel) for t in targets if t.mod == mid}
        for k in (sorted(have) if m.get('kind') != 'ue4ss' else []):     # the UE4SS package's own mods.txt decides its built-ins
            mm = UE4SS_MOD_RE.match(k)
            if mm and (mm.group(1) + '/enabled.txt') not in have:
                folder = next(t.rel for t in targets if t.mod == mid and rel_key(t.rel) == k).rsplit('/', 2)[0]
                targets.append(Target(folder + '/enabled.txt', mid, data=b'', note='generated: starts the mod'))
                have.add(mm.group(1) + '/enabled.txt')
        if unmapped:
            notes.append('%s: %d file(s) stay in the library (docs/extras): %s' % (mid, len(unmapped), ', '.join(unmapped[:4])))
    return targets, notes
