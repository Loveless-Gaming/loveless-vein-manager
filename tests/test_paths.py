# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Every path the manager writes, deletes or backs up stays inside the game folder, whatever a mod set file says.
A set is a file people share, so its map and retire entries are checked when it is loaded, again when a plan is made, and the
finished path once more when the plan is carried out (audit 2026-12-31, P0-1)."""
import json, os
import pytest
from conftest import ROOT, make_zip, write
from vmm.core import UnsafePath, game_path, norm_rel
from vmm.deploy import DeployError, Ledger, Target, apply, make_plan
from vmm.library import Library
from vmm.manifest import ManifestError, ModSet, build_targets

BAD = ['../../x.txt', '../outside/startup.bat', 'Vein/../../x.txt', 'C:/evil.txt', 'C:evil.txt', 'c:\\evil.txt', '/abs/x.txt',
       '\\\\host\\share\\x.txt', '//host/share/x.txt', 'Vein/x.txt:stream', 'Vein/.../x.txt', 'Vein/.. /x.txt', 'Vein/./x.txt',
       'Vein//x.txt', '', '   ', 'Vein/x\0.txt']
GOOD = ['Vein/Binaries/Win64/ue4ss/Mods/X/enabled.txt', 'Vein\\Content\\Paks\\LogicMods\\A_P.pak', 'Vein/Binaries/Win64/dwmapi.dll',
        'Vein/Content/Paks/~mods/z.pak', 'Vein/a..b/c.txt']


def _set(tmp_path, mapping=None, retire=()):
    d = {'schema': 1, 'name': 't', 'mods': [{'id': 'm', 'name': 'm', 'version': '1', 'status': 'install', 'batch': 1,
                                             'archive': 'm.zip', 'map': mapping or {}}],
         'retire': [{'path': r, 'why': 'test', 'batch': 1} for r in retire]}
    p = tmp_path / 'set.json'
    p.write_text(json.dumps(d), encoding='utf-8')
    return str(p)


def test_a_set_that_maps_outside_the_game_fails_to_load(tmp_path):
    """The red test from the audit: map "../../x.txt" must not load."""
    with pytest.raises(ManifestError, match='x.txt'):
        ModSet.load(_set(tmp_path, {'x.txt': '../../x.txt'}))


def test_a_set_that_retires_outside_the_game_fails_to_load(tmp_path):
    with pytest.raises(ManifestError, match='victim'):
        ModSet.load(_set(tmp_path, retire=['../victim']))


@pytest.mark.parametrize('bad', BAD)
def test_every_unsafe_form_is_an_error_in_map_and_retire(tmp_path, bad):
    ms = ModSet(json.load(open(_set(tmp_path, {'x.txt': bad}, retire=[bad]), encoding='utf-8')))
    errs = ms.validate()
    assert any('map' in e for e in errs) and any('retire' in e for e in errs), errs
    if bad.replace('\\', '/').startswith('/'):           # outside a set, leading slashes are stripped: the path stays in the game
        assert game_path(str(tmp_path / 'g'), bad).startswith(str(tmp_path / 'g') + os.sep)
    else:
        with pytest.raises(UnsafePath):
            norm_rel(bad)


@pytest.mark.parametrize('good', GOOD)
def test_ordinary_game_paths_still_pass(tmp_path, good):
    assert ModSet(json.load(open(_set(tmp_path, {'x.txt': good}, retire=[good]), encoding='utf-8'))).validate() == []
    assert norm_rel(good) == good.replace('\\', '/')


def test_a_leading_slash_is_an_error_in_a_set_but_stripped_elsewhere(tmp_path):
    """A set author must write game paths as they are; the manager's own callers keep the old, harmless stripping."""
    assert ModSet(json.load(open(_set(tmp_path, {'x.txt': '/Vein/x.txt'}), encoding='utf-8'))).validate()
    assert norm_rel('/Vein/x.txt/') == 'Vein/x.txt'


def test_map_and_retire_must_be_text(tmp_path):
    ms = ModSet({'schema': 1, 'mods': [{'id': 'm', 'name': 'm', 'version': '1', 'status': 'install', 'batch': 1, 'map': ['a']},
                                       {'id': 'n', 'name': 'n', 'version': '1', 'status': 'install', 'batch': 1, 'map': {'a': 5}}],
                 'retire': [{'path': 7}, 'Vein/x']})
    errs = ' | '.join(ms.validate())
    assert 'm: map' in errs and 'n: map' in errs and errs.count('retire') == 2


def test_the_shipped_sets_still_load():
    ModSet.load(os.path.join(ROOT, 'manifests', 'public.json'))


def _outside(tmp_path, game):
    """A file beside the game folder that must survive, and where a planted file would land."""
    victim = tmp_path / 'victim' / 'precious.txt'
    write(str(victim), b'PRECIOUS')
    return victim, tmp_path / 'outside' / 'startup.bat'


def test_an_unchecked_set_still_cannot_reach_outside(tmp_path, game, data):
    """A set that never went through validate (sources.merged builds one): building its targets refuses the path."""
    victim, planted = _outside(tmp_path, game)
    make_zip(str(tmp_path / 'arch' / 'm.zip'), {'startup.bat': 'PAYLOAD', 'Mod/Scripts/main.lua': 'print(1)'})
    ms = ModSet(json.load(open(_set(tmp_path, {'startup.bat': '../outside/startup.bat'}), encoding='utf-8')))
    lib = Library(data)
    lib.import_archive(str(tmp_path / 'arch' / 'm.zip'), 'm', '1')
    with pytest.raises(UnsafePath):
        build_targets(ms, ['m'], lib)
    with pytest.raises(UnsafePath):
        make_plan(game, [], Ledger(data, game), retire=['../victim'])
    assert not planted.exists() and victim.read_bytes() == b'PRECIOUS'


def test_game_path_refuses_what_norm_rel_would_not_catch(tmp_path, game):
    with pytest.raises(UnsafePath):
        game_path(game, '../victim/precious.txt')
    assert game_path(game, 'Vein/x.txt') == os.path.join(game, 'Vein', 'x.txt')


def test_apply_checks_each_path_on_its_own(tmp_path, game, data):
    """Even a plan whose paths got past every earlier check (changed after planning) writes and deletes nothing outside."""
    victim, planted = _outside(tmp_path, game)
    p = make_plan(game, [Target('Vein/ok.txt', 'm', data=b'ok')], Ledger(data, game))
    p.ops[0].rel = '../outside/startup.bat'
    with pytest.raises((DeployError, UnsafePath)):
        apply(p, data, p.hash(), check_process=False)
    assert not planted.exists() and victim.read_bytes() == b'PRECIOUS'


@pytest.mark.skipif(os.name != 'nt', reason='directory junctions are a Windows thing')
def test_apply_refuses_a_path_through_a_junction_that_leads_out(tmp_path, game, data):
    import _winapi
    victim, _ = _outside(tmp_path, game)
    _winapi.CreateJunction(str(victim.parent), os.path.join(game, 'Vein', 'Link'))
    p = make_plan(game, [Target('Vein/Link/precious.txt', 'm', data=b'OVERWRITTEN')], Ledger(data, game), allow_drift=True)
    with pytest.raises(DeployError, match='outside the game folder'):
        apply(p, data, p.hash(), check_process=False)
    assert victim.read_bytes() == b'PRECIOUS'
