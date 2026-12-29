# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
import os
import pytest
from conftest import write, make_zip
from helpers import fake_pe, fake_pak, fake_utoc
from vmm import checks, pakindex
from vmm.core import EXE, WIN64
from vmm.manifest import ModSet
from vmm.session import Session

MODS = 'Vein/Binaries/Win64/ue4ss/Mods/'


def gp(game, rel):
    return os.path.join(game, *rel.split('/'))


def homestead_and_weightx10(game):
    write(gp(game, MODS + 'Homestead/Scripts/main.lua'), 'print(1)')
    write(gp(game, MODS + 'Homestead/enabled.txt'), '')
    write(gp(game, MODS + 'Homestead/Scripts/config.lua'),
          'local C = {}\nC.STORAGE_MULTIPLIER = 1.65\nC.VEHICLE_MULTIPLIER = 2.5\nC.WORKBENCH_SIZE = 5000\n'
          'C.BACKPACK_MULTIPLIER = 1.65\nC.CARRY_MULTIPLIER = 1.0\nC.QUICKSTACK_KEY = "F7"\nreturn C\n')
    write(gp(game, MODS + 'WeightX10/Scripts/main.lua'), 'print(1)')
    write(gp(game, MODS + 'WeightX10/enabled.txt'), '')
    write(gp(game, MODS + 'WeightX10/Scripts/config.lua'), 'local Config = {\n  Active = true,\n  Multiplier = 10,\n}\nreturn Config\n')


def test_pak_reader_legacy_and_overlap(tmp_path, game, data):
    a = gp(game, 'Vein/Content/Paks/~mods/A_P.pak')
    fake_pak(a, ['Vein/Content/Vein/X/BP_Crate.uasset', 'Vein/Content/Vein/X/BP_Crate.uexp', 'Vein/Content/Mine/New.uasset'])
    fake_pak(gp(game, 'Vein/Content/Paks/~mods/B_P.pak'), ['Content/Vein/X/BP_Crate.uasset'], version=3, mount='../../../Vein/')
    info = pakindex.read(a)
    assert info.version == 8 and info.assets() == ['Vein/Content/Mine/New', 'Vein/Content/Vein/X/BP_Crate']
    assert pakindex.read(gp(game, 'Vein/Content/Paks/~mods/B_P.pak')).files == ['Vein/Content/Vein/X/BP_Crate.uasset']
    F = checks.pak_findings(game, data)
    ov = [f for f in F if f.id == 'pak-overlap']
    assert ov and ov[0].items == ['vein/content/vein/x/bp_crate'] and ov[0].fix['action'] == 'choose'


def test_pak_replacing_vanilla_in_old_format(game, data):
    fake_pak(gp(game, 'Vein/Content/Paks/pakchunk0-Windows.pak'), ['Vein/Content/Vein/X/BP_Crate.uasset'], version=8)
    fake_pak(gp(game, 'Vein/Content/Paks/~mods/Old_P.pak'), ['Vein/Content/Vein/X/BP_Crate.uasset'], version=3)
    F = checks.pak_findings(game, data)
    old = [f for f in F if f.id == 'pak-old-format']
    assert old and old[0].fix == {'action': 'disable-file', 'paths': ['Vein/Content/Paks/~mods/Old_P.pak']}


@pytest.mark.parametrize('sig', [0, 256])
def test_utoc_reader(tmp_path, sig):
    p = str(tmp_path / 'a.utoc')
    files = ['Vein/Content/Vein/X/BP_Crate.uasset', 'Vein/Content/Vein/X/BP_Crate.ubulk', 'Vein/Content/Vein/BP_Y.umap', 'Engine/Z.uasset', 'Top.bin']
    fake_utoc(p, files, sig=sig)
    i = pakindex.read_utoc(p)
    assert sorted(i.files) == sorted(files) and not i.encrypted and not i.nameless
    fake_utoc(p, ['X/BP_Crate.uasset'], mount='../../../Vein/Content/', sig=sig)
    assert pakindex.read_utoc(p).assets() == ['Vein/Content/X/BP_Crate']
    fake_utoc(p, files, flags=11)
    assert pakindex.read_utoc(p).encrypted
    fake_utoc(p, files, names=False)
    assert pakindex.read_utoc(p).nameless


def test_damaged_utoc_is_refused_never_misread(tmp_path):
    p = str(tmp_path / 'a.utoc')
    files = ['Vein/A.uasset', 'Vein/B/C.uasset', 'Vein/B/D.uasset']
    start, end = fake_utoc(p, files)
    whole = open(p, 'rb').read()
    for n in range(end):                                      # cut anywhere up to the end of the list
        write(p, whole[:n])
        with pytest.raises(pakindex.PakError):
            pakindex.read_utoc(p)
    for at in range(start, end):                              # any byte of the list wrong: refused, or only a name reads differently
        write(p, whole[:at] + bytes([whole[at] ^ 0xFF]) + whole[at + 1:])
        try:
            assert len(pakindex.read_utoc(p).files) == len(files)
        except pakindex.PakError:
            pass


def test_mod_container_overlaps_and_replaces_game_assets(game, data):
    paks = 'Vein/Content/Paks/'
    os.remove(gp(game, paks + 'Vein-Windows.pak'))            # not a real pak
    fake_pak(gp(game, paks + 'pakchunk0-Windows.pak'), ['Vein/Config/A.ini'], version=8)
    fake_utoc(gp(game, paks + 'pakchunk0-Windows.utoc'), ['Vein/Content/Vein/X/BP_Crate.uasset'])
    fake_utoc(gp(game, paks + 'global.utoc'), [], names=False)
    index, complete = pakindex.vanilla(gp(game, paks), data.cache)
    assert complete and set(index) == {'vein/config/a', 'vein/content/vein/x/bp_crate'}
    assert pakindex.vanilla(gp(game, paks), data.cache) == (index, True)                # from the cache
    for m in 'AB':
        fake_pak(gp(game, paks + '~mods/%s_P.pak' % m), [], version=8)
    fake_utoc(gp(game, paks + '~mods/A_P.utoc'), ['Vein/Content/Vein/X/BP_Crate.uasset', 'Vein/Content/Mine/New.uasset'])
    fake_utoc(gp(game, paks + '~mods/B_P.utoc'), ['Vein/Content/Mine/New.uasset'])
    F = {f.id: f for f in checks.pak_findings(game, data)}
    assert F['pak-old-format'].items == ['Vein/Content/Vein/X/BP_Crate'] and F['pak-overlap'].items == ['vein/content/mine/new']
    fake_utoc(gp(game, paks + '~mods/B_P.utoc'), ['x'], names=False)
    assert 'pak-no-names' in {f.id for f in checks.pak_findings(game, data)}
    write(gp(game, paks + '~mods/B_P.utoc'), b'broken')
    F = {f.id for f in checks.pak_findings(game, data)}
    assert 'pak-unreadable' in F and 'pak-game-list' not in F
    write(gp(game, paks + 'pakchunk1-Windows.utoc'), b'broken')       # one of the game's own: Health says that it can't see everything
    assert 'pak-game-list' in {f.id for f in checks.pak_findings(game, data)}


def test_game_list_is_not_complete_when_a_file_cannot_be_read(tmp_path):
    d = str(tmp_path / 'Paks')
    assert pakindex.vanilla(d) == ({}, False)
    fake_utoc(os.path.join(d, 'a.utoc'), ['Vein/A.uasset'])
    assert pakindex.vanilla(d) == ({'vein/a': 'a.utoc'}, True)
    write(os.path.join(d, '~mods', 'm.utoc'), b'x')            # a mod's own container says nothing about the game
    assert pakindex.vanilla(d)[1]
    for bad in (dict(flags=11), dict(names=False)):
        fake_utoc(os.path.join(d, 'b.utoc'), ['Vein/B.uasset'], **bad)
        assert pakindex.vanilla(d) == ({'vein/a': 'a.utoc'}, False)
    write(os.path.join(d, 'b.utoc'), b'x')
    assert not pakindex.vanilla(d)[1]


def test_capacity_compounding_found_and_fixed_with_undo(game, data):
    homestead_and_weightx10(game)
    F = checks.capacity_findings(game)
    storage = next(f for f in F if f.title.startswith('Storage'))
    assert 'x16.5' in storage.detail and storage.mod == 'WeightX10'
    s = Session(game, data)
    plan, ids, desc = s.plan_fix(storage.fix)
    s.apply_fix(plan, plan.hash(), ids, check_process=False)
    cfg = checks.mod_configs(game)['Homestead'][1]
    assert cfg.get('STORAGE_MULTIPLIER') == 1 and cfg.entries['WORKBENCH_SIZE'].value is None
    assert cfg.get('VEHICLE_MULTIPLIER') == 2.5                     # only the storage category was fixed
    assert not [f for f in checks.capacity_findings(game) if f.title.startswith('Storage')]
    from vmm.deploy import undo
    undo(data, game, check_process=False)
    assert checks.mod_configs(game)['Homestead'][1].get('STORAGE_MULTIPLIER') == 1.65


def test_key_clash_offers_rebinds(game, data):
    homestead_and_weightx10(game)
    write(gp(game, MODS + 'Other/Scripts/main.lua'), 'RegisterKeyBind(Key.F7, function() end)')
    write(gp(game, MODS + 'Other/enabled.txt'), '')
    eng, sc = checks.engine_findings(game)
    F = checks.key_findings(game, sc)
    f7 = next(f for f in F if 'F7' in f.title)
    opt = f7.fix['options'][0]
    assert opt['mod'] == 'Homestead' and opt['changes'] == {'QUICKSTACK_KEY': 'ALT+F3'}
    s = Session(game, data)
    plan, ids, _ = s.plan_fix(f7.fix, choice=0)
    s.apply_fix(plan, plan.hash(), ids, check_process=False)
    assert checks.mod_configs(game)['Homestead'][1].get('QUICKSTACK_KEY') == 'ALT+F3'


SPRINKLER = ('local useKey = "F7"\nif mine then useKey = mine.ToggleKey end\nif Key[useKey] == nil then useKey = "F7" end\n'
             'RegisterKeyBind(Key[useKey], function() end)\n')


def sprinkler_and_daycounter(game, key):
    for name, main in (('DayCounter', 'local KEY = Key.F7\nRegisterKeyBind(KEY, function() end)'), ('SprinklerRange', SPRINKLER)):
        write(gp(game, MODS + name + '/Scripts/main.lua'), main)
        write(gp(game, MODS + name + '/enabled.txt'), '')
    write(gp(game, MODS + 'SprinklerRange/Scripts/config.lua'), 'return {\n    ToggleKey = "%s",\n}\n' % key)


def test_single_key_mod_is_offered_a_key_it_can_use(game, data):
    sprinkler_and_daycounter(game, 'ALT+F3')                               # what the manager itself used to offer
    F = checks.key_findings(game, checks.engine_findings(game)[1])
    assert [f.title for f in F] == ['Key F7 is bound by DayCounter, SprinklerRange'] and 'falls back to F7' in F[0].detail
    opt, = F[0].fix['options']
    assert opt['mod'] == 'SprinklerRange' and opt['changes'] == {'ToggleKey': 'F6'}
    s = Session(game, data)
    plan, ids, _ = s.plan_fix(F[0].fix, choice=0)
    s.apply_fix(plan, plan.hash(), ids, check_process=False)
    assert not checks.key_findings(game, checks.engine_findings(game)[1])


def test_default_key_a_config_replaces_is_no_clash(game):
    sprinkler_and_daycounter(game, 'PAGE_DOWN')
    assert not checks.key_findings(game, checks.engine_findings(game)[1])


def test_no_key_is_offered_when_none_is_free(game):
    sprinkler_and_daycounter(game, 'F7')
    sc = checks.engine_findings(game)[1]
    sc['mods'].append({'name': 'Hog', 'on': True, 'keys': [k for k in checks.SINGLE_KEY_CANDIDATES if k != 'F7']})
    f7, = checks.key_findings(game, sc)
    assert f7.fix is None


def test_game_keys_f5_f8(game):
    write(gp(game, MODS + 'GPS/Scripts/main.lua'), 'claim(Key.F5, function() end)')
    write(gp(game, MODS + 'GPS/enabled.txt'), '')
    eng, sc = checks.engine_findings(game)
    assert any('VEIN quicksave' in f.title for f in checks.key_findings(game, sc))


def test_modjson_version_and_requirements(game):
    write(gp(game, 'Vein/Binaries/Win64/' + EXE), fake_pe(strings=['FurnitureComponent', 'InventoryComponent']))
    write(gp(game, MODS + 'Good/mod.json'), '{"name":"Good","vein":">=0.024","requires_game":["/Script/Vein.FurnitureComponent"],'
                                            '"tested_with":["0.025h3"]}')
    write(gp(game, MODS + 'Gone/mod.json'), '{"name":"Gone","vein":">=0.024","requires_game":["ItemComponent:Split"]}')
    write(gp(game, MODS + 'Future/mod.json'), '{"name":"Future","vein":">=0.026"}')
    F = checks.modjson_findings(game, '0.025h3')
    ids = sorted((f.mod, f.id) for f in F)
    assert ids == [('Future', 'modjson-version'), ('Gone', 'modjson-requires')]
    assert checks.version_ok('>=0.024, <0.026', '0.025h3') and not checks.version_ok('>=0.025h4', '0.025h3')


def test_update_gate_turns_off_pinned_mods(tmp_path, game, data):
    from vmm.manifest import ModSet
    from vmm.deploy import Ledger
    exe = gp(game, 'Vein/Binaries/Win64/' + EXE)
    write(exe, fake_pe(stamp=0x6AD0F986))
    ms = ModSet({'schema': 1, 'mods': [{'id': 'uh60', 'name': 'UH-60', 'version': '1', 'status': 'install', 'batch': 1,
                                         'kind': 'cpp', 'pinned_build': '0x6AD0F986'},
                                        {'id': 'pk', 'name': 'Pak', 'version': '1', 'status': 'install', 'batch': 1, 'kind': 'pak'}]})
    led = Ledger(data, game)
    led.files = {'a': {'rel': 'a', 'mod': 'uh60', 'sha256': '', 'size': 0}, 'b': {'rel': 'b', 'mod': 'pk', 'sha256': '', 'size': 0}}
    assert checks.update_findings(game, data, ms, led)[0] == []            # first look: remembers the exe
    write(exe, fake_pe(stamp=0x6B000000))
    F, fp = checks.update_findings(game, data, ms, led)
    assert {f.id for f in F} == {'game-updated', 'update-pinned', 'update-pak'}
    assert next(f for f in F if f.id == 'update-pinned').fix == {'action': 'disable', 'mods': ['uh60']}
    F, _ = checks.update_findings(game, data, ms, led)                     # a second look must not swallow the warnings
    assert {f.id for f in F} == {'game-updated', 'update-pinned', 'update-pak'}


def test_after_a_clean_run_only_the_broken_mod_is_still_reported(game, data, monkeypatch):
    from vmm.manifest import ModSet
    from vmm.deploy import Ledger
    exe = gp(game, 'Vein/Binaries/Win64/' + EXE)
    write(exe, fake_pe(stamp=0x6B000000))
    ms = ModSet({'schema': 1, 'mods': [{'id': 'a', 'name': 'A', 'version': '1', 'status': 'install', 'batch': 1, 'kind': 'asi',
                                        'pinned_build': '0x6AD0F986'},
                                       {'id': 'b', 'name': 'B', 'version': '1', 'status': 'install', 'batch': 1, 'kind': 'cpp'}]})
    led = Ledger(data, game)
    led.files = {k: {'rel': k, 'mod': k, 'sha256': '', 'size': 0} for k in ('a', 'b')}
    checks.update_findings(game, data, ms, led)
    write(exe, fake_pe(stamp=0x6B000001))
    assert {f.id for f in checks.update_findings(game, data, ms, led)[0]} == {'game-updated', 'update-pinned', 'update-native'}
    monkeypatch.setattr(checks, 'clean_run_since', lambda g, t: True)
    assert [f.id for f in checks.update_findings(game, data, ms, led)[0]] == ['update-pinned']


def test_clean_run_needs_logs_newer_than_the_exe(game):
    assert not checks.clean_run_since(game, 0)                              # no logs at all


def test_unknown_build_is_said(game, data):
    from vmm.manifest import ModSet
    write(gp(game, 'Vein/Binaries/Win64/' + EXE), fake_pe(stamp=0x6B000002))
    ms = ModSet({'schema': 1, 'mods': [], 'game': {'builds': [{'name': '0.1', 'build': '1', 'exe_stamp': '0x6B000001'}]}})
    assert [f.id for f in checks.update_findings(game, data, ms, None)[0]] == ['game-unknown']


def test_vortex_and_leftovers(game):
    write(gp(game, MODS + 'Old/__folder_managed_by_vortex'), '')
    write(gp(game, MODS + 'Old/Old.log'), 'log')
    F = checks.vortex_findings(game)
    assert [f.id for f in F] == ['vortex-leftovers']
    eng, _ = checks.engine_findings(game)
    lo = next(f for f in eng if f.id == 'leftover')
    assert lo.fix == {'action': 'retire', 'paths': [MODS + 'Old']}
    eng, _ = checks.engine_findings(game, planned_folders={'Old'})
    assert next(f for f in eng if f.id == 'leftover').fix is None


def test_run_all_smoke(game, data):
    homestead_and_weightx10(game)
    F, sc = checks.run_all(game, data)
    assert any(f.id == 'capacity' for f in F)
    assert [f.level for f in F] == sorted([f.level for f in F], key=lambda l: checks.LEVELS[l])


def test_export_is_scrubbed(game, data):
    from vmm import runreport
    user = os.environ.get('USERNAME') or 'nobody'
    write(gp(game, 'Vein/Binaries/Win64/ue4ss/UE4SS.log'), '[2026-12-12 10:00:00.1] UE4SS - v4.0.0\nC:\\Users\\%s\\AppData\\x\n' % user)
    z = runreport.export_help(game, data, [])
    import zipfile
    with zipfile.ZipFile(z) as zz:
        names = zz.namelist()
        assert 'UE4SS.log' in names and 'mods.json' in names
        if len(user) > 3:
            assert user not in zz.read('UE4SS.log').decode()


def test_engine_version_comes_from_the_game_not_a_guess(game, data, monkeypatch):
    ini = os.path.join(game, *WIN64, 'ue4ss', 'UE4SS-settings.ini')
    write(os.path.join(game, *WIN64, 'ue4ss', 'UE4SS.dll'), b'x')
    write(ini, '[EngineVersionOverride]\r\nMajorVersion = 5\r\nMinorVersion = 8\r\n')
    override = lambda **k: [f for f in checks.run_all(game, data, remember=False, **k)[0] if f.id == 'override']
    assert checks.game_engine(game) is None and override() == []                 # unknown: no guess, no "fix"
    monkeypatch.setattr(checks, 'exe_version', lambda p: (5, 8, 4))
    assert override() == []
    monkeypatch.setattr(checks, 'exe_version', lambda p: (5, 9, 0))
    f, = override()
    assert f.fix['changes'] == {'EngineVersionOverride.MajorVersion': '5', 'EngineVersionOverride.MinorVersion': '9'}
    monkeypatch.setattr(checks, 'exe_version', lambda p: (0, 26, 0))             # the studio's own numbering
    assert checks.game_engine(game, ModSet({'schema': 1, 'game': {'engine': '5.8'}})) == '5.8'


@pytest.mark.skipif(os.name != 'nt', reason='Windows only')
def test_exe_version_reads_a_real_file():
    v = checks.exe_version(os.path.join(os.environ['SystemRoot'], 'System32', 'notepad.exe'))
    assert v and v[0] == 10 and checks.exe_version(__file__) is None


def _scan(**keys):
    return {'mods': [{'name': n, 'on': True, 'keys': k} for n, k in keys.items()]}


def test_shared_on_purpose_keys_are_not_reported(game):
    sc = _scan(QuickWheel=['Q', 'X'], MP_StashNearby=['X'], Other=['Q'])
    assert [f.title for f in checks.key_findings(game, sc, None, {'QuickWheel': ['Q', 'X']})] == ['Key Q is bound by Other, VEIN shove']
    assert len(checks.key_findings(game, sc)) == 2


def test_offered_keys_are_safe_to_press():
    assert 'ALT+F4' not in checks.FREE_KEY_CANDIDATES                      # closes the game
    assert not any('+' in k for k in checks.SINGLE_KEY_CANDIDATES)
    base = {k.split('+')[-1] for k in checks.FREE_KEY_CANDIDATES + checks.SINGLE_KEY_CANDIDATES}
    assert not base & ({'F10', 'F11', 'F12'} | set(checks.GAME_KEYS))      # console, full screen, screenshot, VEIN's own


def test_mixed_mod_is_native_only_with_a_dll():
    from types import SimpleNamespace as N
    led = N(files={'1': {'mod': 'a', 'rel': 'x/main.lua'}, '2': {'mod': 'a', 'rel': 'y/a_P.pak'}, '3': {'mod': 'b', 'rel': 'x/dlls/main.DLL'}})
    assert not checks.has_native(led, {'id': 'a', 'kind': 'mixed'})
    assert checks.has_native(led, {'id': 'b', 'kind': 'mixed'}) and checks.has_native(led, {'id': 'c', 'kind': 'cpp'})
