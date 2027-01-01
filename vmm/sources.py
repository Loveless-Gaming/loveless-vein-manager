# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Mods that came through the app: which library version each mod uses, and mods the user added. Kept in <data>\sources.json,
so the curated set file is never rewritten:

  {"use":   {mod id: {"version": library version, "base": the set's own version when this was chosen}},
   "added": [mod entry, ...]}

A choice only counts while the set still says 'base': when the curated set itself moves on, the set wins again.

<data>\accepted-code.json = {sha256: {"file", "mod", "when"}}: the program code (.dll/.asi/.exe) the user said yes to, by content.
A file of its own, because versions up to 0.6.0 would drop it from sources.json. Without it every file is asked about again.
"""
import os, re

from .core import load_json, now_stamp, rel_key, save_json, sha256_file
from .library import LibraryError, list_files, slug
from .manifest import ModSet
from . import nexus

NATIVE = ('.dll', '.asi', '.exe')


def load(data):
    d = load_json(data.file('sources.json'), {}) or {}
    return {'use': dict(d.get('use') or {}), 'added': list(d.get('added') or [])}


def save(data, src):
    save_json(data.file('sources.json'), src)


def merged(ms, src, lib):
    """The set with the user's added mods and version choices on top (a new ModSet; the original is untouched)."""
    if ms is None and not src['added']:
        return None
    raw = dict(ms.raw) if ms else {'schema': 1, 'name': 'My mods'}
    mods = [dict(m) for m in raw.get('mods', [])]
    have = {m['id'] for m in mods}
    mods += [dict(m) for m in src['added'] if m['id'] not in have]
    for m in mods:
        u = src['use'].get(m['id'])
        if not u or u.get('base') != m['version'] or u['version'] == m['version']:
            continue
        rec = lib.record(m['id'], u['version'])
        if not rec:
            continue
        m.update(version=u['version'], archive=rec.get('archive'), set_version=u['base'],
                 nexus=dict(m.get('nexus') or {}, **((rec.get('source') or {}).get('nexus') or {})))
        m.pop('pinned_build', None)                          # it described the old file
    raw['mods'] = mods
    return ModSet(raw, ms.path if ms else None)


def needs_review(m):
    """Why a new version of this mod must not simply be switched to, or ''."""
    if m.get('patches') or m['status'] in ('fix', 'needs-fix'):
        return 'this mod runs with hand-made fixes that were written for the old version'
    if m.get('kind') == 'ue4ss' and not m.get('user'):
        return 'this is the mod loader every other mod depends on'
    return ''


# ------------------------------------------------------------------ program code the user already accepted
ACCEPTED = 'accepted-code.json'


def accepted(data):
    d = load_json(data.file(ACCEPTED), {})
    return d if isinstance(d, dict) else {}


def check_code(ses, mod_id, version, m=None):
    """The program code in this version. -> [{'file', 'sha256', 'state'}], state: known (this exact file was accepted before, or the
    manager already put it into the game) | changed (the game has another file in its place) | new"""
    m = m or {}
    mapping, _ = ses.lib.mapping(mod_id, version, m.get('include'), m.get('exclude'), m.get('map'))
    code = sorted((dst, src) for src, dst in mapping.items() if dst.lower().endswith(NATIVE))
    if not code:
        return []
    here, out = ses.ledger().files, []
    known = set(accepted(ses.data)) | {e['sha256'] for e in here.values() if e['rel'].lower().endswith(NATIVE)}
    for dst, src in code:
        digest = sha256_file(os.path.join(ses.lib.files_dir(mod_id, version), *src.split('/')))
        out.append({'file': dst.rsplit('/', 1)[-1], 'sha256': digest,
                    'state': 'known' if digest in known else 'changed' if rel_key(dst) in here else 'new'})
    return out


def plan_code(ses, plan):
    """The program code a plan would put into the game that was never said yes to: whatever the way there (a new mod
    switched on, Review and apply, a fix). -> [{'file', 'sha256', 'state', 'mod'}], every file once"""
    here = ses.ledger().files
    known = set(accepted(ses.data)) | {e['sha256'] for e in here.values() if e['rel'].lower().endswith(NATIVE)}
    out = {}
    for o in plan.ops:
        if o.kind == 'put' and o.target and o.rel.lower().endswith(NATIVE) and o.target.sha256 not in known:
            out.setdefault(o.target.sha256, {'file': o.rel.rsplit('/', 1)[-1], 'sha256': o.target.sha256, 'mod': o.mod,
                                             'state': 'changed' if rel_key(o.rel) in here else 'new'})
    return list(out.values())


def unknown_code(code):
    """Only what has to be asked about, every file once."""
    return list({c['sha256']: c for c in code if c['state'] != 'known'}.values())


def code_words(code):
    return ['%s (%s)' % (c['file'], c['state']) for c in code]


def accept_code(data, mod_name, code):
    """The user said yes to these files: the very same content is not asked about again, whichever mod brings it."""
    d = accepted(data)
    for c in code:
        d.setdefault(c['sha256'], {'file': c['file'], 'mod': mod_name, 'when': now_stamp()})
    save_json(data.file(ACCEPTED), d)


def _kind(paths):
    low = [p.lower() for p in paths]
    if any(p.endswith('/ue4ss/ue4ss.dll') for p in low):
        return 'ue4ss'                                       # its own mods.txt decides which of its built-in mods run
    k = {n for n, ext in (('lua', '.lua'), ('cpp', '.dll'), ('asi', '.asi'), ('pak', '.pak')) if any(p.endswith(ext) for p in low)}
    return k.pop() if len(k) == 1 else 'mixed' if k else 'other'


# ------------------------------------------------------------------ update check
def check(ses, client):
    """One Nexus call for every listed mod. -> {mod id: {'state', 'have', 'new', 'files', 'saved'}}
    state: update | current | kept (newer file reviewed, the set keeps its own: nexus.reviewed_file) | unknown (cannot tell
    which file this is) | gone (the page was removed)"""
    mods = [m for m in (ses.modset.mods if ses.modset else []) if (m.get('nexus') or {}).get('mod_id')]
    pages = client.mods([m['nexus']['mod_id'] for m in mods]) if mods else {}
    return {m['id']: _status(ses.lib, m, pages.get(m['nexus']['mod_id'])) for m in mods}


def _status(lib, m, page):
    if page is None:
        return {'state': 'gone', 'have': None, 'new': None, 'files': [], 'saved': False}
    have = nexus.identify(page['files'], lib.record(m['id'], m['version']), m.get('archive'))
    new = nexus.newer_file(page['files'], have) if have else None
    if new and new['file_id'] <= (m['nexus'].get('reviewed_file') or 0):
        return {'state': 'kept', 'have': have, 'new': None, 'files': page['files'], 'saved': False}
    if new:
        new = dict(new, mod_name=page['name'])
    return {'state': 'update' if new else 'current' if have else 'unknown', 'have': have, 'new': new, 'files': page['files'],
            'saved': bool(new and lib.has(m['id'], nexus.version_label(new)))}


def owners(ses, info, files):
    """The listed mods this file is a (newer or older) version of: same page and same update chain."""
    out = []
    for m in ses.modset.mods if ses.modset else []:
        if (m.get('nexus') or {}).get('mod_id') != info['mod_id'] or m['status'] == 'skip':
            continue
        have = nexus.identify(files, ses.lib.record(m['id'], m['version']), m.get('archive'))
        if have and not ses.lib.has(m['id'], m['version']) and have['file_id'] == info['file_id']:
            out.append(dict(m, first=True))                  # the very file the set asks for, not downloaded until now
        elif have and (have['file_id'] == info['file_id'] or (have['group'] is not None and have['group'] == info['group'])
                     or (nexus.newer_file(files, have) or {}).get('file_id') == info['file_id']):
            out.append(m)
    return out


# ------------------------------------------------------------------ into the library
def store(ses, path, info, files, md5=None, confirmed=False):
    """Put a checked archive into the library: as a new version of the listed mod(s) it belongs to, else as a mod of the
    user's own (off until ticked). Nothing in the game changes. -> [{'id', 'name', 'version', 'result', 'why'}]
    result: same (already in use) | checked (was added without Nexus, now it knows the file) | ready | review | added"""
    label, digest = nexus.version_label(info), sha256_file(path)
    local = _local(ses, digest)
    if info.get('scan') == 'QUARANTINED':
        raise nexus.NexusError('Nexus has quarantined this file: not adding it.' + (
            ' It is already in your list as "%s", added without a check: switch it off, apply, and remove it.' % local['name'] if local else ''))
    source = {'nexus': {'mod_id': info['mod_id'], 'file_id': info['file_id'], 'version': info['version'], 'name': info['name']},
              'md5': md5, 'confirmed': bool(confirmed)}
    out = []
    for m in owners(ses, info, files):
        cur = ses.lib.record(m['id'], m['version'])
        if cur and cur.get('sha256') == digest:
            out.append({'id': m['id'], 'name': m['name'], 'version': m['version'], 'result': 'same', 'why': ''})
            continue
        if m.get('first'):
            ses.lib.import_archive(path, m['id'], m['version'], source=source)
            out.append({'id': m['id'], 'name': m['name'], 'version': m['version'], 'result': 'added', 'why': ''})
            continue
        ses.lib.import_archive(path, m['id'], label, source=source)
        mapping, _ = ses.lib.mapping(m['id'], label, m.get('include'), m.get('exclude'), m.get('map'))
        why = needs_review(m) or ('' if mapping else 'its files are laid out differently from the version in use')
        out.append({'id': m['id'], 'name': m['name'], 'version': label, 'result': 'review' if why else 'ready', 'why': why})
    if out:
        return out
    if local:
        return [_known_now(ses, local, info, source)]
    mine = next((a for a in load(ses.data)['added'] if (a['nexus'].get('mod_id'), a['nexus'].get('file_id')) == (info['mod_id'], info['file_id'])), None)
    if mine:
        return [{'id': mine['id'], 'name': mine['name'], 'version': mine['version'], 'result': 'same', 'why': ''}]
    return _add_new(ses, path, info.get('mod_name') or info['name'], label, source, 'Added by you from Nexus: %s %s' % (info['name'], info['version']))


def _local(ses, digest):
    """The mod the user added from exactly this file without Nexus knowing about it, or None."""
    return next((a for a in load(ses.data)['added'] if not (a.get('nexus') or {}).get('mod_id')
                 and (ses.lib.record(a['id'], a['version']) or {}).get('sha256') == digest), None)


def _known_now(ses, entry, info, source):
    """A file that was added while Nexus could not be asked is added again, and now Nexus knows it: the same entry, from here on with its
    page, so it gets update checks. Its files, and whether it is on, stay as they are."""
    rec = ses.lib.record(entry['id'], entry['version'])
    save_json(os.path.join(ses.lib.path(entry['id'], entry['version']), 'record.json'), dict(rec, source=source))
    src = load(ses.data)
    a = next(a for a in src['added'] if a['id'] == entry['id'])
    a.update(nexus=source['nexus'], notes='Added by you from a file; Nexus knows it as %s %s' % (info['name'], info['version']))
    a.pop('unchecked', None)
    save(ses.data, src)
    ses.reload_set()
    return {'id': a['id'], 'name': a['name'], 'version': a['version'], 'result': 'checked', 'why': ''}


def store_local(ses, path, unchecked=False):
    """An archive Nexus does not know (from GitHub, a friend, your own mod), or, with unchecked, one it could not be asked about: the user
    has agreed to add it as it is."""
    digest = sha256_file(path)
    mine = next((a for a in load(ses.data)['added'] if (ses.lib.record(a['id'], a['version']) or {}).get('sha256') == digest), None)
    if mine:
        return [{'id': mine['id'], 'name': mine['name'], 'version': mine['version'], 'result': 'same', 'why': ''}]
    name = os.path.splitext(os.path.basename(path))[0]
    return _add_new(ses, path, name, 'file-' + digest[:8], {'local': os.path.basename(path)},
                    'Added by you from a file; Nexus could not be asked about it' if unchecked else 'Added by you from a file; not checked against Nexus',
                    **({'unchecked': True} if unchecked else {}))


def remove(ses, mod_id):
    """Take a mod the user added off the list, with its files in the library. Refused while it is on or still in the game."""
    src = load(ses.data)
    if mod_id not in {a['id'] for a in src['added']}:
        raise LibraryError('Only mods you added yourself can be removed from the list.')
    if mod_id in ses.profile_ids() or mod_id in ses.ledger().mods():
        raise LibraryError('This mod is still in the game. Switch it off, click "Review and apply", then remove it.')
    src['added'] = [a for a in src['added'] if a['id'] != mod_id]
    src['use'].pop(mod_id, None)
    save(ses.data, src)
    if slug(mod_id) == mod_id:                               # the library folder is named exactly so; anything else is not ours
        import shutil
        shutil.rmtree(os.path.join(ses.lib.root, mod_id), ignore_errors=True)
    ses.reload_set()


def _add_new(ses, path, name, label, source, note, **more):
    src = load(ses.data)
    taken = {m['id'] for m in (ses.modset.mods if ses.modset else [])} | {a['id'] for a in src['added']}
    base = slug(name)[:40].strip('-')
    mid = next(x for x in [base] + ['%s-%d' % (base, n) for n in range(2, 99)]
               if x not in taken and not os.path.isdir(os.path.join(ses.lib.root, x)))
    ses.lib.import_archive(path, mid, label, source=source)
    mapping, _ = ses.lib.mapping(mid, label)
    if not mapping:
        import shutil
        some = ', '.join(list_files(ses.lib.files_dir(mid, label))[:5])
        shutil.rmtree(os.path.join(ses.lib.root, mid))        # the folder made two lines up
        raise LibraryError('This archive has no files the manager knows how to place in VEIN (it holds: %s).' % some)
    src['added'].append(dict({'id': mid, 'name': name, 'version': label, 'status': 'install', 'batch': 0,
                              'user': True, 'kind': _kind(mapping.values()), 'archive': os.path.basename(path),
                              'nexus': source.get('nexus') or {}, 'notes': note}, **more))
    save(ses.data, src)
    ses.reload_set()
    return [{'id': mid, 'name': src['added'][-1]['name'], 'version': label, 'result': 'added', 'why': ''}]


def mod_id_from(text):
    """A Nexus mod number from a pasted page address (VEIN only) or a bare number."""
    t = text.strip()
    m = re.match(r'^(?:https?://)?(?:www\.|next\.)?nexusmods\.com/(?:games/)?([\w-]+)/mods/(\d+)', t, re.I)
    if m:
        if m.group(1).lower() != nexus.NEXUS_DOMAIN:
            raise ValueError('That page is for another game (%s).' % m.group(1))
        return int(m.group(2))
    if re.fullmatch(r'\d{1,8}', t):
        return int(t)
    raise ValueError('That is not a VEIN mod page address.')
