# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
import json, os, struct
import pytest
from vmm import install


@pytest.fixture
def fake_reg(monkeypatch):
    store = {}
    monkeypatch.setattr(install, 'reg_get', lambda path, name='': store.get(path, {}).get(name))
    monkeypatch.setattr(install, 'reg_set', lambda path, values: store.setdefault(path, {}).update(values))
    def delete(path):
        for k in [k for k in store if k == path or k.startswith(path + '\\')]:
            del store[k]
    monkeypatch.setattr(install, 'reg_delete_tree', delete)
    return store


@pytest.fixture(autouse=True)
def keyed(monkeypatch):
    monkeypatch.setattr('vmm.nexus.keyed_downloads', lambda: True)


def test_lnk_is_well_formed(tmp_path):
    p = str(tmp_path / 'a.lnk')
    install.write_lnk(p, r'C:\Programs\LovelessVein\LovelessVein.exe', workdir=r'C:\Programs\LovelessVein', icon='x.exe',
                      description='Loveless')
    b = open(p, 'rb').read()
    assert struct.unpack_from('<I', b)[0] == 0x4C and b[4:20] == bytes.fromhex('0114020000000000c000000000000046')
    flags = struct.unpack_from('<I', b, 20)[0]
    assert flags & 0x02 and flags & 0x80 and flags & 0x10
    info_size = struct.unpack_from('<I', b, 0x4C)[0]
    base_off = struct.unpack_from('<I', b, 0x4C + 16)[0]
    assert b[0x4C + base_off:].startswith(b'C:\\Programs\\LovelessVein\\LovelessVein.exe\0')
    assert 'Loveless'.encode('utf-16-le') in b[0x4C + info_size:] and b.endswith(b'\0\0\0\0')


def test_install_uninstall_roundtrip(tmp_path, data, fake_reg, monkeypatch):
    src = tmp_path / 'dist' / 'LovelessVein'
    (src / '_internal').mkdir(parents=True)
    (src / 'LovelessVein.exe').write_bytes(b'MZ')
    monkeypatch.setenv('APPDATA', str(tmp_path / 'appdata'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    dest = install.install(data, dest=str(tmp_path / 'Programs' / 'LovelessVein'), src=str(src), log=lambda *_: None)
    assert os.path.isfile(os.path.join(dest, 'LovelessVein.exe'))
    start, desk = install.shortcut_paths()
    assert os.path.isfile(start) and os.path.isfile(desk)
    assert fake_reg[install.UNINSTALL_KEY]['UninstallString'].endswith('--uninstall')
    install.uninstall(data, log=lambda *_: None)
    assert not os.path.exists(dest) and not os.path.exists(start) and install.UNINSTALL_KEY not in fake_reg


def test_nxm_register_forward_and_restore(data, fake_reg, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr('vmm.nexus.keyed_downloads', lambda: False)
        with pytest.raises(OSError):
            install.register_nxm_handler(data, 'x.exe')      # not in a public copy before Nexus registers it
    vortex = '"C:\\Program Files\\Vortex\\Vortex.exe" -d "%1"'
    fake_reg[install.NXM_CMD] = {'': vortex}
    install.register_nxm_handler(data, r'C:\P\LovelessVein.exe')
    assert 'LovelessVein.exe' in fake_reg[install.NXM_CMD]['']
    launched = []
    url = 'nxm://skyrimspecialedition/mods/1/files/2?key=abc&expires=1&user_id=9'
    assert install.handle_nxm(data, url, launch=lambda cmd, **k: launched.append(cmd)) == 'forwarded'
    assert launched == ['"C:\\Program Files\\Vortex\\Vortex.exe" -d "%s"' % url]
    vurl = 'nxm://vein/mods/219/files/1234?key=k&expires=99&user_id=9'
    assert install.handle_nxm(data, vurl) == 'queued'
    q = install.take_links(data)
    assert q[0]['mod'] == 219 and q[0]['file'] == 1234 and q[0]['key'] == 'k' and install.take_links(data) == []
    assert '--data "%s"' % data.root in fake_reg[install.NXM_CMD]['']
    install.unregister_nxm_handler(data)
    assert fake_reg[install.NXM_CMD][''] == vortex


def test_install_points_installed_exe_at_the_data_root(tmp_path, data, fake_reg, monkeypatch):
    import sys
    from vmm.core import DataRoot
    src = tmp_path / 'dist' / 'LovelessVein'
    src.mkdir(parents=True)
    (src / 'LovelessVein.exe').write_bytes(b'MZ')
    monkeypatch.setenv('APPDATA', str(tmp_path / 'appdata'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    monkeypatch.delenv('VMM_DATA', raising=False)
    dest = install.install(data, dest=str(tmp_path / 'P' / 'LovelessVein'), src=str(src), log=lambda *_: None)
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'executable', os.path.join(dest, 'LovelessVein.exe'))
    assert DataRoot().root == data.root                       # what the shortcut / uninstaller / nxm handler will open
    vortex = '"C:\\Vortex.exe" -d "%1"'
    fake_reg[install.NXM_CMD] = {'': vortex}
    install.register_nxm_handler(DataRoot())
    launched = []
    assert install.handle_nxm(DataRoot(), 'nxm://cyberpunk2077/mods/1/files/2?key=a', launch=lambda c, **k: launched.append(c)) == 'forwarded'
    left = install.uninstall(DataRoot(), log=lambda *_: None)
    assert left == dest and fake_reg[install.NXM_CMD][''] == vortex      # frozen + running from dest: removed after exit


def test_install_refuses_source_tree(tmp_path, data, fake_reg):
    with pytest.raises(RuntimeError):
        install.install(data, dest=str(tmp_path / 'x'), src=str(tmp_path), log=lambda *_: None)


def test_moving_to_another_data_folder_keeps_the_previous_link_handler(tmp_path, data, fake_reg):
    from vmm.core import DataRoot
    me3 = '"C:\\ME3\\ME3.exe" --nxmlink "%1"'
    fake_reg[install.NXM_CMD] = {'': me3}
    install.register_nxm_handler(data, r'C:\P\LovelessVein.exe')
    new = DataRoot(str(tmp_path / 'new-data'))
    install.register_nxm_handler(new, r'C:\P\LovelessVein.exe')
    assert new.root in fake_reg[install.NXM_CMD]['']
    launched = []
    assert install.handle_nxm(new, 'nxm://masseffect/mods/1/files/2?key=a', launch=lambda c, **k: launched.append(c)) == 'forwarded'
    assert launched[0].startswith('"C:\\ME3')
    install.unregister_nxm_handler(new)
    assert fake_reg[install.NXM_CMD][''] == me3
