# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen test of the Nexus tab: key, update check, premium and free downloads, links, own files, no key in any output."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
QtW = pytest.importorskip('PySide6.QtWidgets')
from PySide6.QtWidgets import QFileDialog, QInputDialog
from conftest import make_zip
from test_gui import batch, win                                      # noqa: F401  the window fixture
from test_nexus import KEY, info_for, windows
from vmm import gui_nexus, install, keystore, nexus, sources

pytestmark = windows


class FakeClient:
    premium, asked, log = True, 0, None

    def __init__(self, key=None):
        self.key = key

    def validate(self):
        FakeClient.asked += 1
        if self.key != KEY:
            raise nexus.NexusError('Nexus did not accept the API key.')
        return {'name': 'Tess', 'premium': FakeClient.premium}

    def mods(self, ids):
        return {i: {'name': 'Homestead', 'files': self.files} if i == 600 else None for i in ids}

    def by_md5(self, md5):
        return [(600, 9)] if md5 == self.md5 else []

    def download_url(self, mod, fid, key=None, expires=None):
        FakeClient.log.append((mod, fid, key, expires))
        return 'https://x/y'

    def download(self, url, folder, info, progress=None, resume=False, tag=None):
        os.makedirs(folder, exist_ok=True)
        assert resume and tag == {}
        assert progress(50, 100) and progress(100, 100)
        p = os.path.join(folder, 'new.zip')
        import shutil
        shutil.copyfile(self.zip, p)
        return {'path': p, 'md5': self.md5, 'confirmed': True}


@pytest.fixture
def tab(win, tmp_path, monkeypatch):                          # noqa: F811
    win.nexus.keyed = True                                    # a copy that may use a key (see nexus.keyed_downloads)
    import hashlib, json
    z = make_zip(str(tmp_path / 'dl' / 'renamed.zip'), {'Homestead/Scripts/main.lua': 'two', 'Homestead/Scripts/config.lua': 'return {}\n'})
    d = json.load(open(win.set_path))
    d['mods'][0]['nexus'] = {'mod_id': 600}
    open(win.set_path, 'w').write(json.dumps(d))
    win.open_session()
    batch(win, 1)
    win.review_profile()
    old = win.session.lib.record('homestead', '1')
    FakeClient.files = [info_for(b'', mod_id=600, file_id=5, category='OLD_VERSION', bytes=old['size']), info_for(b'', mod_id=600, bytes=77)]
    FakeClient.zip, FakeClient.md5 = z, hashlib.md5(open(z, 'rb').read()).hexdigest()
    FakeClient.premium, FakeClient.asked, FakeClient.log = True, 0, []
    monkeypatch.setattr(gui_nexus.NexusTab, 'client_class', FakeClient)
    t = win.nexus
    t.opened = []
    monkeypatch.setattr(t, 'open_url', t.opened.append)
    monkeypatch.setattr(install, 'handler_is_ours', lambda: True)
    t.fill()
    return t


def enter(monkeypatch, tab, key):
    monkeypatch.setattr(QInputDialog, 'getText', staticmethod(lambda *a, **k: (key, True)))
    tab.enter_key()


def in_game(win):                                             # noqa: F811
    return open(os.path.join(win.game, 'Vein', 'Binaries', 'Win64', 'ue4ss', 'Mods', 'Homestead', 'Scripts', 'main.lua')).read()


def test_premium_update_from_check_to_game(tab, win, monkeypatch, data):      # noqa: F811
    tab.check()                                               # needs no key
    assert 'update available' in tab.table.item(0, 5).text() and FakeClient.asked == 0
    enter(monkeypatch, tab, KEY)
    assert 'premium' in tab.who.text() and keystore.load() == KEY
    tab.table.setCurrentCell(0, 0)
    tab.get_update()
    assert FakeClient.log == [(600, 9, None, None)] and in_game(win) == 'x' and 'the new version is here' in win.msgs[-1][1]
    win.msgs[-1][2]['Use it now']()
    assert in_game(win) == 'two'
    assert win.session.modset.by_id['homestead']['version'] == '2-f9'
    monkeypatch.setattr(QInputDialog, 'getItem', staticmethod(lambda *a, **k: ('1', True)))
    tab.table.setCurrentCell(0, 0)
    tab.switch()
    assert in_game(win) == 'x'
    # the key must be in no file under the data folder, and not in the help export
    from vmm import runreport
    z = runreport.export_help(win.game, data, [])
    import zipfile
    blobs = [open(os.path.join(d, f), 'rb').read() for d, _, fs in os.walk(data.root) for f in fs]
    blobs += [zipfile.ZipFile(z).read(n) for n in zipfile.ZipFile(z).namelist()]
    assert blobs and not any(KEY.encode() in b for b in blobs) and KEY not in str([m[:2] for m in win.msgs])


def test_buttons_on_the_downloads_page(tab, win, monkeypatch):      # noqa: F811
    """Pause, go on and cancel, with the window free all the time."""
    enter(monkeypatch, tab, KEY)
    page, seen, real = win.downloads, [], FakeClient.download

    def slow(self, url, folder, info, progress=None, resume=False, tag=None):
        progress(20, 100)
        row = page.rows[tab.queue.active()[0]['id']]
        seen.append((win.isEnabled(), sorted(k for k, b in row.buttons.items() if not b.isHidden())))
        row.buttons['pause'].click()
        assert not progress(30, 100)
        raise nexus.Cancelled('Download cancelled.')
    monkeypatch.setattr(FakeClient, 'download', slow)
    tab.get(FakeClient.files[1], FakeClient.files)
    item, = tab.queue.active()
    row = page.rows[item['id']]
    assert seen == [(True, ['cancel', 'pause'])] and item['state'] == 'paused' and 'Paused' in row.words.text()
    assert not row.buttons['resume'].isHidden() and row.buttons['resume'].accessibleName() == 'Resume: Alpha'
    monkeypatch.setattr(FakeClient, 'download', real)
    row.buttons['resume'].click()
    assert item['state'] == 'done' and page.rows == {} and win.session.lib.has('homestead', '2-f9')
    monkeypatch.setattr(FakeClient, 'download', slow)
    other = dict(FakeClient.files[1], file_id=10)
    tab.get(other, FakeClient.files)
    page.rows[tab.queue.active()[0]['id']].buttons['cancel'].click()
    assert tab.queue.active() == [] and tab.queue.history()[0]['state'] == 'cancelled'


def test_program_code_asks_again(tab, win, monkeypatch, tmp_path):      # noqa: F811
    import shutil
    make_zip(str(tmp_path / 'dll.zip'), {'Homestead/Scripts/main.lua': 'two', 'Homestead/dlls/main.dll': 'MZ', 'Homestead/Scripts/config.lua': 'return {}\n'})
    shutil.copyfile(str(tmp_path / 'dll.zip'), FakeClient.zip)
    enter(monkeypatch, tab, KEY)
    asked = []
    monkeypatch.setattr(tab, 'ask', lambda t: (asked.append(t), 'program code' not in t)[1])
    tab.check()
    tab.table.setCurrentCell(0, 0)
    tab.get_update()
    assert 'program code' in win.msgs[-1][1] and asked == []
    win.msgs[-1][2]['Use it now']()
    assert 'main.dll (new)' in asked[-1] and in_game(win) == 'x' and win.session.lib.has('homestead', '2-f9')
    tab.use('homestead', '2-f9')                              # "No" is not remembered
    assert len(asked) == 2 and in_game(win) == 'x' and sources.accepted(win.data) == {}
    monkeypatch.setattr(tab, 'ask', lambda t: (asked.append(t), True)[1])
    tab.use('homestead', '2-f9')
    assert len(asked) == 3 and in_game(win) == 'two' and len(sources.accepted(win.data)) == 1
    win.undo_newest()                                         # out of the game again: the "Yes" still counts
    assert in_game(win) == 'x'
    tab.use('homestead', '2-f9')
    assert len(asked) == 3 and in_game(win) == 'two'
    res = [{'id': 'homestead', 'name': 'Homestead', 'version': '2-f9', 'result': 'ready', 'why': ''}]
    tab.stored(res, True)
    assert 'same as you already accepted' in win.msgs[-1][1] and 'trust the author' not in win.msgs[-1][1]


def test_rejected_key_is_not_saved(tab, monkeypatch):
    with pytest.raises(nexus.NexusError):
        enter(monkeypatch, tab, 'x' * 40)
    assert not keystore.exists()


def test_free_account_goes_through_the_site_and_the_link(tab, win, monkeypatch, data):      # noqa: F811
    FakeClient.premium = False
    enter(monkeypatch, tab, KEY)
    tab.check()
    tab.table.setCurrentCell(0, 0)
    tab.get_update()
    assert FakeClient.log == [] and tab.opened == ['https://www.nexusmods.com/vein/mods/600?tab=files&file_id=9&nmm=1']
    install.handle_nxm(data, 'nxm://vein/mods/600/files/9?key=abc&expires=99&user_id=1')
    assert tab.queue.of(600)['state'] == 'link'
    win.check_nxm_queue()
    assert FakeClient.log == [(600, 9, 'abc', '99')] and len(tab.queue.items) == 1 and tab.queue.items[0]['state'] == 'done'
    win.msgs[-1][2]['Use it now']()
    assert in_game(win) == 'two'
    assert install.take_links(data) == []


def test_without_a_key(tab, win, data):                       # noqa: F811
    tab.check()
    tab.table.setCurrentCell(0, 0)
    tab.get_update()
    assert tab.opened == ['https://www.nexusmods.com/vein/mods/600?tab=files&file_id=9'] and FakeClient.log == []
    install.handle_nxm(data, 'nxm://vein/mods/600/files/9?key=abc&expires=99')
    win.check_nxm_queue()
    assert 'no API key' in win.msgs[-1][1] and FakeClient.log == []


def test_own_downloads_are_recognised_by_content(tab, win, monkeypatch, tmp_path):      # noqa: F811
    empty = tmp_path / 'dl' / 'placeholder(1).zip'
    empty.write_bytes(b'')
    other = make_zip(str(tmp_path / 'dl' / 'other.zip'), {'a': 'b'})
    monkeypatch.setattr(QFileDialog, 'getOpenFileNames', staticmethod(lambda *a, **k: ([str(empty), other, FakeClient.zip], '')))
    tab.add_files()
    texts = ' '.join(m[1] for m in win.msgs)
    assert 'placeholder(1).zip: empty' in texts and 'other.zip: This archive has no files the manager knows' in texts   # asked first, then refused
    win.msgs[-1][2]['Use it now']()
    assert in_game(win) == 'two' and tab.queue.history()[0]['state'] == 'done'


@pytest.fixture
def silent(tab, monkeypatch):
    """Nexus does not answer until silent.on is False. It counts how often it was asked."""
    class Net:
        on, asked = True, 0
    real = FakeClient.by_md5

    def by_md5(self, md5):
        Net.asked += 1
        if Net.on:
            raise nexus.NoAnswer('Could not reach Nexus (gaierror).')
        return real(self, md5)
    monkeypatch.setattr(FakeClient, 'by_md5', by_md5)
    return Net


def test_files_can_be_added_while_nexus_is_silent(tab, win, silent, monkeypatch, tmp_path):      # noqa: F811
    empty, asked = tmp_path / 'dl' / 'empty.zip', []
    empty.write_bytes(b'')
    other = make_zip(str(tmp_path / 'dl' / 'Lamp.zip'), {'Lamp/Scripts/main.lua': 'lamp'})
    monkeypatch.setattr(tab, 'ask', lambda text: asked.append(text) or False)
    tab.add_paths([FakeClient.zip, other, str(empty)])
    assert silent.asked == 1 and len(asked) == 1 and 'renamed.zip\nLamp.zip' in asked[0]      # one try and one question for all
    assert 'empty.zip: empty' in win.msgs[-1][1] and 'Lamp' not in win.msgs[-1][1]
    assert sources.load(win.data)['added'] == [] and tab.queue.history() == []             # no: nothing stays behind
    monkeypatch.setattr(tab, 'ask', lambda text: True)
    tab.add_paths([FakeClient.zip, other])
    mine = sources.load(win.data)['added']
    assert [m['name'] for m in mine] == ['renamed', 'Lamp'] and all(m['unchecked'] and not m['nexus'] for m in mine)
    assert not {m['id'] for m in mine} & set(win.session.profile_ids()) and in_game(win) != 'two'      # in the list, off, nothing in the game
    assert win.session.modset.by_id['lamp']['unchecked']


def test_the_check_is_made_up_for_later(tab, win, silent, tmp_path):      # noqa: F811
    lamp = make_zip(str(tmp_path / 'dl' / 'Lamp.zip'), {'Lamp/Scripts/main.lua': 'lamp'})
    tab.add_paths([lamp])
    import hashlib
    silent.on, FakeClient.md5 = False, hashlib.md5(open(lamp, 'rb').read()).hexdigest()
    page = [info_for(b'', mod_id=600, file_id=9, name='Lamp main', bytes=os.path.getsize(lamp))]      # a page of which nothing else is in the list
    FakeClient.files = page
    d = win.session.modset.by_id['homestead']
    d['nexus'] = {'mod_id': 1}
    tab.add_paths([lamp])
    m, = sources.load(win.data)['added']
    assert 'check is done' in win.msgs[-1][1] and m['id'] == 'lamp' and m['nexus']['file_id'] == 9 and 'unchecked' not in m
    assert sources._status(win.session.lib, win.session.modset.by_id['lamp'], {'name': 'Lamp', 'files': page})['state'] == 'current'      # updates work from now on
    tab.add_paths([lamp])
    assert 'already use this file' in win.msgs[-1][1] and len(sources.load(win.data)['added']) == 1


def test_a_blocked_file_that_got_in_unchecked_is_named(tab, win, silent, tmp_path):      # noqa: F811
    lamp = make_zip(str(tmp_path / 'dl' / 'Lamp.zip'), {'Lamp/Scripts/main.lua': 'lamp'})
    tab.add_paths([lamp])
    import hashlib
    silent.on, FakeClient.md5 = False, hashlib.md5(open(lamp, 'rb').read()).hexdigest()
    FakeClient.files = [info_for(b'', mod_id=600, file_id=9, scan='QUARANTINED')]
    tab.add_paths([lamp])
    assert 'quarantined' in win.msgs[-1][1] and 'already in your list as "Lamp"' in win.msgs[-1][1]


def test_a_browser_download_is_never_taken_by_its_size_alone(tab, win, silent):      # noqa: F811
    with pytest.raises(nexus.NexusError, match='not checked and not added.*Add a downloaded file'):
        tab._arrived({'mod_id': 600, 'file_id': 9, 'group': '', 'info': {}}, FakeClient.zip)
    assert sources.load(win.data)['added'] == []


def test_no_answer_offers_the_browser(tab, win):               # noqa: F811
    tab.no_answer('Could not reach Nexus (gaierror).')
    win.msgs[-1][2]['Open Nexus in the browser']()
    assert 'still works' in win.msgs[-1][1] and tab.opened == [nexus.GAME_PAGE]
    win.browse.wanted, win.browse.page = 600, None
    win.browse.no_page(7, 'x')                                 # not the mod that is open: nothing happens
    assert not win.browse.open_btn.isEnabled()
    win.browse.no_page(600, 'Could not reach Nexus.')
    win.browse.open()
    assert win.browse.open_btn.isEnabled() and tab.opened[-1].endswith('/vein/mods/600?tab=files')


def test_a_link_waits_while_a_job_runs(tab, win, data):       # noqa: F811
    install.handle_nxm(data, 'nxm://vein/mods/600/files/9?key=abc&expires=99')
    win.setEnabled(False)
    win.check_nxm_queue()
    win.setEnabled(True)
    assert len(install.take_links(data)) == 1
