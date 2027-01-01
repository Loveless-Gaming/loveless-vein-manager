# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Safe mode: launch VEIN with no mods, then put everything back.

enter() renames Win64\dwmapi.dll (UE4SS never loads, so no Lua/C++ mod runs), Win64\version.dll (no ASI mods) and
Content\Paks\~mods + LogicMods (no mod paks) to '<name>.vmm-safe', and records it in state.json. exit() renames them
back. If the manager closes or crashes in between, the next start sees 'safe_mode' in state.json and restores.
Renames only: nothing is copied or deleted, and the ledger's hashes stay valid.
"""
import os

from .core import WIN64, PAK_MODS, Damaged, load_state, save_state, state_problem, now_stamp, GuardError, process_running, EXE

SUFFIX = '.vmm-safe'
TARGETS = ('/'.join(WIN64) + '/dwmapi.dll', '/'.join(WIN64) + '/version.dll', '/'.join(PAK_MODS),
           'Vein/Content/Paks/LogicMods')


def _state(data):
    return load_state(data)


def active(data):
    return _state(data).get('safe_mode')


def enter(game, data, check_process=True):
    if check_process and process_running(EXE):
        raise GuardError('VEIN is running. Close it first.')
    why = state_problem(data)
    if why:
        raise Damaged(why)                         # before anything is renamed: it could not be recorded
    if active(data):
        return active(data)['moved']
    moved = []
    try:
        for rel in TARGETS:
            p = os.path.join(game, *rel.split('/'))
            if os.path.exists(p) and not os.path.exists(p + SUFFIX):
                os.rename(p, p + SUFFIX)
                moved.append(rel)
    except OSError:
        for rel in moved:
            p = os.path.join(game, *rel.split('/'))
            os.rename(p + SUFFIX, p)
        raise
    st = _state(data)
    st['safe_mode'] = {'game': game, 'moved': moved, 'since': now_stamp()}
    save_state(data, st)
    return moved


def exit(game, data, check_process=True):
    sm = active(data)
    if not sm:
        return []
    if check_process and process_running(EXE):
        raise GuardError('VEIN is still running. Close it first.')
    game = sm.get('game') or game                  # the folder it was started in, even if another one is open now
    back, problems = [], []
    for rel in sm['moved']:
        p = os.path.join(game, *rel.split('/'))
        if os.path.exists(p + SUFFIX):
            if os.path.exists(p):
                problems.append(rel)           # something new was put there meanwhile: leave both, report
                continue
            os.rename(p + SUFFIX, p)
            back.append(rel)
    st = _state(data)
    if problems:
        st['safe_mode']['moved'] = problems
    else:
        st.pop('safe_mode', None)
    save_state(data, st)
    if problems:
        raise GuardError('could not restore (a new file is in the way): %s' % ', '.join(problems))
    return back
