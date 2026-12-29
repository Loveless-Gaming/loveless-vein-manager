# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Edits to files the game itself rewrites (Vein\Saved\Config\Windows\*.ini): not owned by the ledger (they would show
as 'changed' after every launch), but every save is backed up first and can be undone.
Record: data/ledger/external.json = [{id, time, path, backup, sha_before, sha_after, changes, state}]."""
import os, shutil

from .core import atomic_write, file_stamp, load_json, now_stamp, save_json, sha256_file, process_running, EXE, GuardError

SAVED_CONFIG = ('Vein', 'Saved', 'Config', 'Windows')
GAME_INIS = ('GameUserSettings.ini', 'Engine.ini', 'Game.ini', 'Input.ini')


def _rec_path(data):
    return os.path.join(data.ledger, 'external.json')


def history(data):
    return load_json(_rec_path(data), []) or []


def save(data, path, new_text, changes=None, check_process=True, encoding='utf-8'):
    if check_process and process_running(EXE):
        raise GuardError('VEIN is running: it rewrites its config when it closes. Close it first.')
    path = os.path.abspath(path)
    rid = '%s-%s' % (file_stamp(), os.urandom(2).hex())
    bdir = os.path.join(data.backups, 'external', rid)
    os.makedirs(bdir, exist_ok=True)
    before = None
    backup = None
    if os.path.isfile(path):
        backup = os.path.join(bdir, os.path.basename(path))
        shutil.copy2(path, backup)
        before = sha256_file(path)
    atomic_write(path, new_text.encode(encoding))
    recs = history(data)
    recs.append({'id': rid, 'time': now_stamp(), 'path': path, 'backup': backup, 'sha_before': before,
                 'sha_after': sha256_file(path), 'changes': changes or {}, 'state': 'done'})
    save_json(_rec_path(data), recs)
    return rid


def undo(data, rid=None, force=False, check_process=True):
    """Put the newest (or the given) edit's backup back. Refuses if the file changed since, unless force."""
    if check_process and process_running(EXE):
        raise GuardError('VEIN is running. Close it first.')
    recs = history(data)
    live = [r for r in recs if r['state'] == 'done' and (rid is None or r['id'] == rid)]
    if not live:
        raise GuardError('nothing to undo')
    r = live[-1]
    cur = sha256_file(r['path']) if os.path.isfile(r['path']) else None
    if cur != r['sha_after'] and not force:
        raise GuardError('%s changed since that edit (the game rewrites it on exit); undo with force to restore the '
                         'backup anyway' % os.path.basename(r['path']))
    if r['backup']:
        shutil.copy2(r['backup'], r['path'])
    elif os.path.isfile(r['path']):
        os.replace(r['path'], r['path'] + '.vmm-removed-' + r['id'])
    r['state'] = 'undone'
    save_json(_rec_path(data), recs)
    return r['id']
