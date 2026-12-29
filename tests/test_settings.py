# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
import os
import pytest
from conftest import write
from vmm import settingsfiles, extedit
from vmm.core import GuardError
from vmm.session import Session

MODS = 'Vein/Binaries/Win64/ue4ss/Mods/'


def gp(game, rel):
    return os.path.join(game, *rel.split('/'))


def setup(game):
    write(gp(game, 'Vein/Binaries/Win64/ue4ss/UE4SS-settings.ini'), '[General]\r\nbUseUObjectArrayCache = false\r\n'
          '[EngineVersionOverride]\r\nMajorVersion = 5\r\nMinorVersion = 6\r\n')
    write(gp(game, 'Vein/Saved/Config/Windows/GameUserSettings.ini'), '[/Script/Engine.GameUserSettings]\nFrameRateLimit=0.000000\n')
    write(gp(game, MODS + 'Homestead/Scripts/config.lua'), 'local C = {}\nC.STORAGE_MULTIPLIER = 1.65 -- crates\n'
          'C.QUICKSTACK_KEY = "F7"\nC.ON = true\nC.SIZE = nil\nC.CALC = C.STORAGE_MULTIPLIER * 2\nreturn C\n')
    write(gp(game, MODS + 'Homestead/mod.json'), '{"name":"Homestead","settings":{"STORAGE_MULTIPLIER":{"type":"number","default":1}}}')


def test_find_and_rows(game):
    setup(game)
    F = {f.label: f for f in settingsfiles.find_files(game)}
    assert set(F) == {'UE4SS-settings.ini', 'GameUserSettings.ini', 'Homestead: Scripts/config.lua'}
    assert F['GameUserSettings.ini'].external and not F['UE4SS-settings.ini'].external
    rows = {k: (v, kind, c) for k, v, kind, c in F['Homestead: Scripts/config.lua'].rows()}
    assert rows['STORAGE_MULTIPLIER'][:2] == ('1.65', 'number') and 'crates' in rows['STORAGE_MULTIPLIER'][2]
    assert rows['QUICKSTACK_KEY'][:2] == ('F7', 'string') and rows['ON'][0] == 'true' and rows['SIZE'][0] == 'nil'
    assert rows['CALC'][1] == 'expr'
    assert settingsfiles.schema_for(game, F['Homestead: Scripts/config.lua'])['STORAGE_MULTIPLIER']['default'] == 1


def test_typed_changes(game):
    setup(game)
    sf = next(f for f in settingsfiles.find_files(game) if f.kind == 'lua')
    ch = settingsfiles.changes_from(sf, {'STORAGE_MULTIPLIER': '2', 'QUICKSTACK_KEY': 'F10', 'ON': 'false', 'SIZE': '5000'})
    assert ch == {'STORAGE_MULTIPLIER': 2, 'QUICKSTACK_KEY': 'F10', 'ON': False, 'SIZE': 5000}
    with pytest.raises(ValueError):
        settingsfiles.changes_from(sf, {'STORAGE_MULTIPLIER': 'lots'})
    with pytest.raises(ValueError):
        settingsfiles.changes_from(sf, {'CALC': '3'})
    new, diff = settingsfiles.preview(sf, ch)
    assert 'C.QUICKSTACK_KEY = "F10"' in new and '-- crates' in new and '+C.ON = false' in diff


def test_unmanaged_mod_config_saves_through_ledger_with_undo(game, data):
    setup(game)
    sf = next(f for f in settingsfiles.find_files(game) if f.kind == 'lua')
    s = Session(game, data)
    plan, ids, _ = s.plan_fix({'action': 'config', 'rel': sf.rel, 'changes': {'STORAGE_MULTIPLIER': 1}})
    s.apply_fix(plan, plan.hash(), ids, check_process=False)
    assert 'C.STORAGE_MULTIPLIER = 1 -- crates' in sf.text()
    from vmm.deploy import undo
    undo(data, game, check_process=False)
    assert 'C.STORAGE_MULTIPLIER = 1.65' in sf.text()


def test_external_save_and_undo(game, data):
    setup(game)
    sf = next(f for f in settingsfiles.find_files(game) if f.external)
    orig = sf.text()
    new, _ = settingsfiles.preview(sf, {'/Script/Engine.GameUserSettings.FrameRateLimit': '120.000000'})
    extedit.save(data, sf.path, new, check_process=False)
    assert 'FrameRateLimit=120.000000' in sf.text()
    extedit.undo(data, check_process=False)
    assert sf.text() == orig
    with pytest.raises(GuardError):
        extedit.undo(data, check_process=False)


def test_external_undo_refuses_after_game_rewrite(game, data):
    setup(game)
    sf = next(f for f in settingsfiles.find_files(game) if f.external)
    extedit.save(data, sf.path, sf.text().replace('0.000000', '60.000000'), check_process=False)
    write(sf.path, '[rewritten by the game]\n')
    with pytest.raises(GuardError):
        extedit.undo(data, check_process=False)
    extedit.undo(data, force=True, check_process=False)
    assert 'FrameRateLimit=0.000000' in sf.text()
