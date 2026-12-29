# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
import os
from conftest import make_zip
from vmm.deploy import Ledger, verify
from vmm.manifest import ModSet
from vmm.session import Session
import json

MODS = 'Vein/Binaries/Win64/ue4ss/Mods/'


def setup_set(tmp_path):
    arch = tmp_path / 'arch'
    make_zip(str(arch / 'h.zip'), {'Homestead/Scripts/main.lua': 'x', 'Homestead/Scripts/config.lua':
                                   'local C = {}\nC.STORAGE_MULTIPLIER = 1.65\nC.QUICKSTACK_KEY = "F7"\nreturn C\n'})
    make_zip(str(arch / 'p.zip'), {'Thing_P.pak': b'PAK'})
    d = {'schema': 1, 'name': 's', 'archive_dirs': [str(arch)], 'mods': [
        {'id': 'homestead', 'name': 'Homestead', 'version': '1', 'status': 'install', 'batch': 1, 'archive': 'h.zip'},
        {'id': 'pk', 'name': 'Pak', 'version': '1', 'status': 'install', 'batch': 2, 'archive': 'p.zip'}]}
    p = tmp_path / 'set.json'
    p.write_text(json.dumps(d))
    return str(p)


def test_fix_on_managed_file_becomes_an_overlay_that_survives_redeploy(tmp_path, game, data):
    s = Session(game, data, setup_set(tmp_path))
    p = s.plan_batch(2)
    s.apply(p, p.hash(), ids=s.modset.ids_through(2), check_process=False)
    fix = {'action': 'config', 'rel': MODS + 'Homestead/Scripts/config.lua', 'changes': {'QUICKSTACK_KEY': 'F10'}}
    plan, ids, desc = s.plan_fix(fix)
    assert 'kept across updates' in desc and s.overlays() == {}             # nothing saved before apply
    s.apply_fix(plan, plan.hash(), ids, check_process=False)
    assert s.overlays() == {'homestead': {'Homestead/Scripts/config.lua': {'QUICKSTACK_KEY': 'F10'}}}
    assert '"F10"' in open(os.path.join(game, *(MODS + 'Homestead/Scripts/config.lua').split('/'))).read()
    assert s.plan_profile(s.profile_ids()).empty                           # a redeploy keeps the change
    assert verify(data, game)['changed'] == []


def test_disable_managed_pak_removes_it_from_the_profile(tmp_path, game, data):
    s = Session(game, data, setup_set(tmp_path))
    p = s.plan_batch(2)
    s.apply(p, p.hash(), ids=s.modset.ids_through(2), check_process=False)
    plan, ids, desc = s.plan_fix({'action': 'disable-file', 'paths': ['Vein/Content/Paks/~mods/Thing_P.pak']})
    assert ids == ['homestead'] and [o.kind for o in plan.ops] == ['delete']
    s.apply_fix(plan, plan.hash(), ids, check_process=False)
    assert s.profile_ids() == ['homestead'] and Ledger(data, game).mods() == {'homestead': 3}


def test_named_profiles(tmp_path, game, data):
    s = Session(game, data, setup_set(tmp_path))
    s.save_named_profile('safe', ['homestead'])
    assert s.profiles() == ['safe'] and s.load_named_profile('safe') == ['homestead']


def test_undo_restores_overlays_and_profile(tmp_path, game, data):
    s = Session(game, data, setup_set(tmp_path))
    p = s.plan_batch(1)
    s.apply(p, p.hash(), ids=s.modset.ids_through(1), check_process=False)
    fix = {'action': 'config', 'rel': MODS + 'Homestead/Scripts/config.lua', 'changes': {'QUICKSTACK_KEY': 'F10'}}
    plan, ids, _ = s.plan_fix(fix)
    s.apply_fix(plan, plan.hash(), ids, check_process=False)
    assert s.overlays()
    s.undo(check_process=False)
    assert s.overlays() == {} and s.plan_profile(s.profile_ids()).empty
    assert '"F7"' in open(os.path.join(game, *(MODS + 'Homestead/Scripts/config.lua').split('/'))).read()
    p = s.plan_batch(2)
    s.apply(p, p.hash(), ids=s.modset.ids_through(2), check_process=False)
    assert s.profile_ids() == ['homestead', 'pk']
    s.undo(check_process=False)
    assert s.profile_ids() == ['homestead'] and s.plan_profile(s.profile_ids()).empty


def test_missing_archive_points_at_the_inbox(tmp_path, game, data):
    import shutil
    import pytest as _pt
    from vmm.library import LibraryError
    sp = setup_set(tmp_path)
    shutil.rmtree(str(tmp_path / 'arch'))
    s = Session(game, data, sp)
    with _pt.raises(LibraryError) as e:
        s.plan_batch(1)
    assert data.file('inbox') in str(e.value)
    os.makedirs(data.file('inbox'))
    make_zip(data.file('inbox', 'h.zip'), {'Homestead/Scripts/main.lua': 'x'})
    assert not s.plan_batch(1).empty
