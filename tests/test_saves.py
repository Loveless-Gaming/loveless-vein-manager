# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
import os, struct
import pytest
from conftest import write
from vmm import saves


def fstr(s):
    b = s.encode() + b'\0'
    return struct.pack('<i', len(b)) + b


def fake_save(path, name='1', classes=('/Script/Vein.Plant', '/Game/Vein/X/BP_A.BP_A_C'), settings=None, body=b'\0' * 1000,
              cut=False, version=8, again=None):
    settings = settings if settings is not None else {'vein.Time.TimeMultiplier': 16.0, 'vein.Permadeath': 0.0,
                                                       'vein.StaggerChance': 0.1}
    b = b'VEINSAVE' + struct.pack('<I', version) + fstr(name) + struct.pack('<q', 639278212610230000) + b'\0' + fstr('ChamplainValley')
    b += struct.pack('<I', version if again is None else again) + (b'\x07' * 16 if version >= 10 else b'')
    b += struct.pack('<I', len(classes)) + b''.join(fstr(c) for c in classes) + struct.pack('<I', 42) + body
    b += struct.pack('<I', len(settings)) + b''.join(fstr(k) + struct.pack('<f', v) for k, v in settings.items()) + b'\0' * 4
    write(path, b[:-30] if cut else b)


@pytest.mark.parametrize('version', [8, 10])
def test_read_header_and_world_settings(tmp_path, version):
    p = str(tmp_path / '1.vns')
    fake_save(p, version=version)
    i = saves.read(p)
    assert (i.version, i.name, i.map, i.records, len(i.classes)) == (version, '1', 'ChamplainValley', 42, 2)
    assert i.saved.year == 2026 and i.problems == []
    assert i.settings == {'vein.Time.TimeMultiplier': 16, 'vein.Permadeath': 0, 'vein.StaggerChance': 0.1}


@pytest.mark.parametrize('version', [8, 10])
def test_health_finds_nothing_wrong_with_a_good_save(tmp_path, version):
    fake_save(str(tmp_path / '1.vns'), version=version)
    assert [level for level, _, _ in saves.health(str(tmp_path))] == ['info', 'info']


@pytest.mark.parametrize('version', [7, 9, 11])
def test_unknown_format_says_so_and_nothing_else(tmp_path, version):
    p = str(tmp_path / '1.vns')
    fake_save(p, version=version, settings={})
    i = saves.read(p)
    assert i.problems == ['save format version %d is new to this manager, so it was not checked' % version]
    assert (i.name, i.map, i.records, i.classes) == ('1', 'ChamplainValley', None, [])
    assert [level for level, _, _ in saves.health(str(tmp_path))] == ['warn', 'info', 'info']


@pytest.mark.parametrize('version', [8, 10])
def test_damaged_header(tmp_path, version):
    p = str(tmp_path / '1.vns')
    fake_save(p, version=version, again=3)
    assert 'header damaged: it names two formats, %d and 3' % version in saves.read(p).problems
    fake_save(p, version=version, body=b'')
    whole = open(p, 'rb').read()
    end = whole.index(struct.pack('<I', 42), 60) + 4           # the record count is the last thing in the header
    for n in range(8, end):
        write(p, whole[:n])
        assert any('header damaged' in x for x in saves.read(p).problems), n
    write(p, whole[:end])
    assert not any('header damaged' in x for x in saves.read(p).problems)


def test_cut_file_and_bad_magic(tmp_path):
    p = str(tmp_path / 'cut.vns')
    fake_save(p, cut=True)
    assert any('cut short' in x for x in saves.read(p).problems)
    q = str(tmp_path / 'x.vns')
    write(q, b'NOTASAVE' + b'\0' * 100)
    assert saves.read(q).problems == ['not a VEIN save (no VEINSAVE header)']


def test_mod_classes_and_health(tmp_path):
    d = str(tmp_path / 'saves')
    fake_save(os.path.join(d, '1.vns'), version=10, classes=('/Script/Vein.Plant', '/Game/Vein/X/BP_A.BP_A_C', '/Game/Mods/Cool/BP_C.BP_C_C',
                                               '/Game/Vein/New/BP_Modded.BP_Modded_C'))
    i = saves.read(os.path.join(d, '1.vns'))
    assert saves.mod_classes(i, {'vein/content/vein/x/bp_a'}) == ['/Game/Mods/Cool/BP_C.BP_C_C', '/Game/Vein/New/BP_Modded.BP_Modded_C']
    H = saves.health(d, {'vein/content/vein/x/bp_a'})
    assert any('2 class(es) from mods' in t for _, t, _ in H)


def test_game_objects_are_not_called_mods_when_the_game_list_is_unknown(tmp_path):
    d = str(tmp_path / 'saves')
    fake_save(os.path.join(d, '1.vns'), version=10, classes=('/Game/Vein/X/BP_A.BP_A_C', '/Game/Mods/Cool/BP_C.BP_C_C'))
    H = saves.health(d, None)
    assert any('uses 1 class(es) from mods' in t for _, t, _ in H) and any(t == saves.ONLY_OWN_FOLDER for _, t, _ in H)


def test_an_older_save_may_hold_objects_that_an_update_removed(tmp_path):
    d, game = str(tmp_path / 'saves'), {'vein/content/vein/x/bp_a'}
    C = ('/Game/Vein/X/BP_A.BP_A_C', '/Game/Vein/X/BP_Gone.BP_Gone_C', '/Game/Mods/Cool/BP_C.BP_C_C')
    for v in (8, 10):
        fake_save(os.path.join(d, '%d.vns' % v), version=v, classes=C)
    assert saves.missing_classes(saves.read(os.path.join(d, '8.vns')), game) == ([C[2]], [C[1]])
    assert saves.missing_classes(saves.read(os.path.join(d, '10.vns')), game) == ([C[1], C[2]], [])
    H = [(level, t) for level, t, _ in saves.health(d, game)]
    assert ('info', "8.vns (older save) has 1 class(es) the game doesn't have now") in H and ('warn', '8.vns uses 1 class(es) from mods') in H
    assert ('warn', '10.vns uses 2 class(es) from mods') in H and saves.ONLY_OWN_FOLDER not in [t for _, t in H]


def test_a_format_8_save_is_current_on_a_game_before_0_026(tmp_path):
    d = str(tmp_path / 'saves')
    fake_save(os.path.join(d, '8.vns'), version=8, classes=('/Game/Vein/X/BP_A.BP_A_C', '/Game/Vein/New/BP_Modded.BP_Modded_C'))
    old, new = {'vein/content/vein/x/bp_a': 'pakchunk0-Windows.pak'}, {'vein/content/vein/x/bp_a': 'pakchunk0-Windows.utoc'}
    assert (saves.game_format(old), saves.game_format(new)) == (8, 10)
    assert ('warn', '8.vns uses 1 class(es) from mods') in [h[:2] for h in saves.health(d, set(old), current=8)]
    assert not any(level == 'warn' for level, _, _ in saves.health(d, set(new), current=10))


def test_shrinking_autosave_flagged(tmp_path):
    d = str(tmp_path / 'saves')
    a, b = os.path.join(d, 'Autosave_A.vns'), os.path.join(d, 'Autosave_B.vns')
    fake_save(a, body=b'\0' * 100000)
    fake_save(b, body=b'\0' * 1000)
    os.utime(a, (1000, 1000))
    os.utime(b, (2000, 2000))
    assert any('smaller than the autosave before it' in t for _, t, _ in saves.health(d))


def test_backup_copies_only(tmp_path, data):
    p = str(tmp_path / 'saves' / '1.vns')
    fake_save(p)
    before = open(p, 'rb').read()
    dest = saves.backup(data, [p], 'test')
    assert open(os.path.join(dest, '1.vns'), 'rb').read() == before and open(p, 'rb').read() == before
    assert saves.backups(data)[0]['files'] == ['1.vns']
