# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
from vmm.library import layout

W = 'Vein/Binaries/Win64/'
M = W + 'ue4ss/Mods/'


def test_ue4ss_mod_and_shared_and_docs():
    m, un = layout(['CureQuest/Scripts/main.lua', 'CureQuest/Scripts/config.lua', 'CureQuest/ForModders/Heli/Scripts/main.lua',
                    'ModKit/Scripts/main.lua', 'shared/modmenu/core.lua', 'READ ME FIRST.txt'])
    assert m['CureQuest/Scripts/main.lua'] == M + 'CureQuest/Scripts/main.lua'
    assert m['CureQuest/ForModders/Heli/Scripts/main.lua'] == M + 'CureQuest/ForModders/Heli/Scripts/main.lua'   # nested = outer mod
    assert m['shared/modmenu/core.lua'] == M + 'shared/modmenu/core.lua'
    assert un == ['READ ME FIRST.txt']


def test_game_rooted_ue4ss_folder_pak_asi():
    m, _ = layout(['Pack/Vein/Binaries/Win64/dwmapi.dll', 'Pack/Vein/Content/Paks/~mods/x_P.pak'])
    assert m['Pack/Vein/Binaries/Win64/dwmapi.dll'] == W + 'dwmapi.dll'
    assert m['Pack/Vein/Content/Paks/~mods/x_P.pak'] == 'Vein/Content/Paks/~mods/x_P.pak'
    m, _ = layout(['ue4ss/Mods/Quick Stash/Scripts/main.lua'])
    assert m['ue4ss/Mods/Quick Stash/Scripts/main.lua'] == M + 'Quick Stash/Scripts/main.lua'
    m, un = layout(['KeroseneMod_P.pak', 'a/Thing.asi', 'a/Thing.ini', 'a/other.ini'])
    assert m['KeroseneMod_P.pak'] == 'Vein/Content/Paks/~mods/KeroseneMod_P.pak'
    assert m['a/Thing.asi'] == W + 'Thing.asi' and m['a/Thing.ini'] == W + 'Thing.ini'
    assert un == ['a/other.ini']
    m, _ = layout(['BlackhawkNoOp/dlls/main.dll', 'BlackhawkNoOp/enabled.txt'])
    assert m['BlackhawkNoOp/enabled.txt'] == M + 'BlackhawkNoOp/enabled.txt'


def test_include_exclude():
    files = [W + 'ue4ss/Mods/A/Scripts/main.lua', W + 'ue4ss/Mods/B/Scripts/main.lua', W + 'dwmapi.dll']
    m, _ = layout(files, include=[W + 'ue4ss/Mods/A/*'])
    assert list(m) == [W + 'ue4ss/Mods/A/Scripts/main.lua']
    m, _ = layout(files, exclude=['*.dll'])
    assert len(m) == 2


def test_mod_folder_missing_from_the_archive():
    files = ['Scripts/main.lua', 'Scripts/config.lua', 'enabled.txt']
    assert layout(files)[0] == {}                                             # no name known
    m, un = layout(files, name='weight-management')
    assert m['Scripts/config.lua'] == M + 'weight-management/Scripts/config.lua' and len(m) == 3 and un == []
    m, _ = layout(['A/Scripts/main.lua', 'Scripts/main.lua'], name='x')         # a real mod folder is there: the old rules
    assert m == {'A/Scripts/main.lua': M + 'A/Scripts/main.lua'}


def test_rename_waits_for_a_virus_scanner(tmp_path, monkeypatch):
    from vmm import library
    real, n = library.os.replace, []

    def busy(a, b):
        n.append(1)
        if len(n) < 3:
            raise PermissionError(5, 'Access is denied')
        return real(a, b)
    monkeypatch.setattr(library.os, 'replace', busy); monkeypatch.setattr(library.time, 'sleep', lambda s: None)
    (tmp_path / 'a.importing').mkdir()
    library.put_in_place(str(tmp_path / 'a.importing'), str(tmp_path / 'a'))
    assert (tmp_path / 'a').is_dir() and len(n) == 3
    monkeypatch.setattr(library.os, 'replace', lambda a, b: (_ for _ in ()).throw(PermissionError(5, 'x')))
    (tmp_path / 'b.importing').mkdir()
    try:
        library.put_in_place(str(tmp_path / 'b.importing'), str(tmp_path / 'b'))
        assert False
    except library.LibraryError as e:
        assert 'virus scan' in str(e)
    assert not (tmp_path / 'b.importing').exists()
