# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Browsing Nexus without a key, files that arrive in Downloads, files Nexus does not know, removing mods, the public data."""
import os, sys
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
import pytest
QtW = pytest.importorskip('PySide6.QtWidgets')
from PySide6.QtWidgets import QInputDialog, QMessageBox
from conftest import ROOT, make_zip
from test_gui import batch, win                                      # noqa: F401
from test_nexus import Web, info_for, zip_bytes, KEY
from vmm import gui_browse, gui_nexus, install, nexus, sources
from vmm.library import LibraryError, layout
from vmm.manifest import ModSet
from vmm.session import Session

NODE = {'modId': 236, 'name': 'UE4SS <b>x</b>', 'version': '4', 'summary': 'Loader', 'updatedAt': '2026-12-15T20:18:00Z', 'createdAt':
        '2026-12-12T00:00:00Z', 'downloads': 1781, 'endorsements': 9, 'adultContent': False, 'thumbnailUrl':
        'https://staticdelivery.nexusmods.com/a.jpg', 'author': None, 'uploader': {'name': 'M'}}
FILE = {'fileId': 9, 'groupId': 1, 'name': 'Alpha', 'version': '2', 'category': 'MAIN', 'date': 1797803653, 'sizeInBytes': 100, 'size': 1,
        'primary': True, 'scannedV2': 'VERIFIED'}


def test_search_sends_words_as_variables_and_hides_adult_mods():
    w = Web({'data': {'mods': {'totalCount': 41, 'nodes': [NODE]}}})
    r = w.client(KEY).search('  sto*rage"} ', 'downloads', 20)
    body = json.loads(w.api[0].data)
    f = body['variables']['f']
    assert r['total'] == 41 and r['mods'][0]['author'] == 'M' and r['mods'][0]['updated'] == '2026-12-15'
    assert f['adultContent'] == [{'value': False, 'op': 'EQUALS'}] and f['filter'][0]['name'][0]['value'] == 'sto rage"}'
    assert 'rage' not in body['query'] and body['variables']['o'] == 20 and body['variables']['s'] == [{'downloads': {'direction': 'DESC'}}]
    assert not w.api[0].has_header('Apikey')                  # browsing never sends the key
    w = Web({'data': {'mods': {'totalCount': 0, 'nodes': []}}})
    w.client().search('', 'name', 0, adult=True)
    f = json.loads(w.api[0].data)['variables']['f']
    assert 'adultContent' not in f and 'filter' not in f
    with pytest.raises(nexus.NexusError):
        Web({'errors': [{'message': 'no'}], 'data': None}).client().search('x')


def test_details_and_plain_text():
    need = [{'modId': '236', 'modName': 'UE4SS', 'notes': '', 'url': '', 'externalRequirement': False, 'gameId': '8175'},
            {'modId': None, 'modName': None, 'notes': '', 'url': 'https://x', 'externalRequirement': True, 'gameId': None}]
    w = Web({'data': {'mod': {'name': 'A', 'description': '[b]Hi[/b]<br />[img]https://x/y.png[/img][*]one &amp; two [E] [0.026]',
                              'modRequirements': {'nexusRequirements': {'nodes': need}}},
                      'modFiles': [dict(FILE, fileId=3, category='OLD_VERSION'), FILE, dict(FILE, fileId=12, category='OPTIONAL')]}})
    p = w.client().details(5)
    assert [f['file_id'] for f in p['files']] == [9, 12] and len(p['all_files']) == 3
    assert [n['mod_id'] for n in p['needs']] == [236, None] and p['text'] == 'Hi\n\n  - one & two [E] [0.026]'
    with pytest.raises(nexus.NexusError):
        Web({'data': {'mod': None}}).client().details(5)


def test_pictures_only_from_the_nexus_picture_server():
    w = Web(blob=b'img')
    c = w.client(KEY)
    assert c.image('https://staticdelivery.nexusmods.com/a.jpg') == b'img' and not w.files[0].has_header('Apikey')
    for bad in ('http://staticdelivery.nexusmods.com/a.jpg', 'https://evil.example/a.jpg', 'https://staticdelivery.nexusmods.com.evil.example/a', '', None):
        assert c.image(bad) is None
    assert len(w.files) == 1


class Fake:
    calls, pages = [], {}

    def __init__(self, key=None):
        assert key is None

    def search(self, text, sort, offset, adult, count=20):
        Fake.calls.append((text, sort, offset, adult))
        return {'total': 45, 'mods': [nexus._hit(dict(NODE, modId=600 + offset)), nexus._hit(NODE)]}

    def details(self, i):
        f = nexus._file(i, FILE)
        return {'mod_id': i, 'name': 'Alpha <img src=x>', 'text': 'text', 'files': [f], 'all_files': [f],
                'needs': [{'name': 'UE4SS', 'notes': '', 'mod_id': 236}] if i != 236 else []}

    def image(self, url):
        return None

    def by_md5(self, md5):
        return Fake.md5.get(md5, [])

    def mods(self, ids):
        return {i: {'name': 'Alpha', 'files': [nexus._file(i, dict(FILE, sizeInBytes=Fake.size))]} for i in ids}


@pytest.fixture
def tab(win, monkeypatch, tmp_path):                          # noqa: F811
    Fake.calls, Fake.md5, Fake.size = [], {}, 100
    monkeypatch.setattr(gui_nexus.NexusTab, 'client_class', Fake)
    monkeypatch.setattr(gui_browse.BrowseTab, 'work', lambda self, fn, done, failed=None: done(fn()))
    monkeypatch.setattr(install, 'downloads_dir', lambda: str(tmp_path / 'dl'))
    os.makedirs(tmp_path / 'dl')
    win.opened = []
    monkeypatch.setattr(win.nexus, 'open_url', win.opened.append)
    return win.browse


def test_browse_tab(tab, win):                                # noqa: F811
    assert Fake.calls == []                                   # nothing is asked before the tab is opened
    win.pages.setCurrentWidget(tab)
    assert Fake.calls == [('', 'updated', 0, False)] and tab.list.count() == 2 and tab.count.text() == '1-2 of 45'
    assert tab.next.isEnabled() and not tab.prev.isEnabled()
    tab.turn(1)
    assert Fake.calls[-1][2] == 20 and tab.prev.isEnabled()
    tab.text.setText('box')
    tab.search()
    assert Fake.calls[-1] == ('box', 'updated', 0, False)
    tab.list.setCurrentRow(0)
    assert tab.page['mod_id'] == 600 and tab.get_btn.isEnabled() and 'UE4SS' in tab.needs.text()
    from PySide6.QtCore import Qt
    assert tab.title.textFormat() == Qt.PlainText and tab.title.text() == 'Alpha <img src=x>'
    assert 'Not tested' in tab.note.text()
    tab.show_needed()
    assert tab.page['mod_id'] == 236


def test_file_from_the_browser_is_noticed_and_added(tab, win, tmp_path, monkeypatch):     # noqa: F811
    import hashlib
    win.pages.setCurrentWidget(tab)
    tab.list.setCurrentRow(0)
    old = make_zip(str(tmp_path / 'dl' / 'old.zip'), {'Alpha/Scripts/main.lua': 'x'})
    os.utime(old, (1, 1))
    blob = zip_bytes({'Alpha/Scripts/main.lua': 'x', 'Alpha/enabled.txt': ''})
    Fake.size, Fake.md5 = len(blob), {hashlib.md5(blob).hexdigest(): [(600, 9)]}
    tab.page['all_files'][0]['bytes'] = len(blob)
    tab.get()
    n = win.nexus
    assert win.opened == ['https://www.nexusmods.com/vein/mods/600?tab=files&file_id=9'] and n.queue.of(600)['state'] == 'browser'
    n.check_downloads()
    assert n.queue.of(600)                                            # nothing there yet
    (tmp_path / 'dl' / 'other.zip').write_bytes(blob + b'1')  # another size: not ours
    (tmp_path / 'dl' / 'new.zip').write_bytes(blob)
    n.check_downloads()
    assert n.queue.of(600)                                    # seen once: may still be growing
    n.check_downloads()
    assert n.queue.of(600) is None and n.queue.history()[0]['state'] == 'done'
    added = sources.load(win.data)['added']
    assert [(a['name'], a['nexus']['mod_id'], a['kind']) for a in added] == [('Alpha', 600, 'lua')]
    assert tab.mine(600) == 'In your list' and '[In your list]' in tab.list.item(0).text()
    tone, text, acts = win.msgs[-1]
    assert tone == 'good' and 'switched off' in text and win.mods_page.on_ids() == set()
    acts['Switch it on']()                                    # one click further: it waits for the review, like every switch
    assert win.mods_page.pending == {added[0]['id']: True} and win.pages.currentWidget() is win.mods_page


def test_unknown_file_is_added_only_after_asking_and_can_be_removed(tab, win, tmp_path, monkeypatch):    # noqa: F811
    p = make_zip(str(tmp_path / 'My Mod.zip'), {'MyMod/Scripts/main.lua': 'x'})
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(lambda *a, **k: QMessageBox.No))
    win.nexus.add_paths([p])
    assert sources.load(win.data)['added'] == []
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(lambda *a, **k: QMessageBox.Yes))
    win.nexus.add_paths([p])
    win.nexus.add_paths([p])                                  # the same file twice: still one mod
    a, = sources.load(win.data)['added']
    assert a['id'] == 'my-mod' and a['nexus'] == {}
    s = win.session
    plan = s.plan_profile(['my-mod'])
    s.apply(plan, plan.hash(), ids=['my-mod'], check_process=False)
    with pytest.raises(LibraryError):
        sources.remove(s, 'my-mod')                           # still in the game
    plan = s.plan_profile([])
    s.apply(plan, plan.hash(), ids=[], check_process=False)
    win.refresh()
    assert win.mods_page.item(a['id']).text(1) == 'My Mod'
    win.mods_page.remove(win.session.modset.by_id[a['id']])
    assert sources.load(win.data)['added'] == [] and not s.lib.has('my-mod', a['version']) and 'my-mod' not in win.session.modset.by_id
    with pytest.raises(LibraryError):
        sources.remove(s, 'homestead')                        # belongs to the set


def test_profiles_and_filter(win, monkeypatch):               # noqa: F811
    from PySide6.QtCore import Qt
    monkeypatch.setattr(QInputDialog, 'getText', staticmethod(lambda *a, **k: ('Base/..\\ building', True)))
    batch(win, 1)
    win.save_profile()
    assert win.session.profiles() == ['Base.. building']
    win.mods_page.set_checked(set())
    assert win.checked_ids() == []
    win.tick_profile(win.profile_box.findText('Base.. building'))
    assert win.checked_ids() == ['homestead']
    page = win.mods_page
    page.search.setText('pak')
    assert [it.data(0, Qt.UserRole) for it in page.items() if not it.isHidden() and not it.parent().isHidden()] == ['pk']


UE = {'Vein/Binaries/Win64/dwmapi.dll': b'MZ', 'Vein/Binaries/Win64/ue4ss/UE4SS.dll': b'MZ',
      'Vein/Binaries/Win64/ue4ss/Mods/mods.txt': 'Keybinds : 1\n', 'Vein/Binaries/Win64/ue4ss/Mods/BPML/Scripts/main.lua': 'x'}


def test_new_user_with_the_public_data(tmp_path, game, data):
    """No mods in the set: UE4SS and a mod come from Nexus, install, update and undo."""
    s = Session(game, data, os.path.join(ROOT, 'manifests', 'public.json'))
    assert s.modset.mods == [] and s.modset.batches() == []
    z = make_zip(str(tmp_path / 'u.zip'), UE)
    i = info_for(b'', mod_id=236, file_id=702, mod_name='UE4SS ( VEIN )', group=1)
    assert sources.store(s, z, i, [i], 'm', True)[0]['result'] == 'added'
    m, = s.modset.mods
    assert m['kind'] == 'ue4ss' and sources.needs_review(m) == ''
    plan = s.plan_profile([m['id']])
    assert not any('BPML/enabled.txt' in o.rel for o in plan.ops)          # its own mods.txt decides
    s.apply(plan, plan.hash(), ids=[m['id']], check_process=False)
    z2 = make_zip(str(tmp_path / 'u2.zip'), dict(UE, **{'Vein/Binaries/Win64/ue4ss/UE4SS.dll': b'MZ2'}))
    j = info_for(b'', mod_id=236, file_id=900, version='5', mod_name='UE4SS ( VEIN )', group=1)
    r, = sources.store(s, z2, j, [dict(i, category='OLD_VERSION'), j], 'm', True)
    assert r['result'] == 'ready' and r['id'] == m['id']
    plan = s.plan_use(r['id'], r['version'])
    s.apply_use(plan, plan.hash(), check_process=False)
    dll = os.path.join(game, 'Vein', 'Binaries', 'Win64', 'ue4ss', 'UE4SS.dll')
    assert open(dll, 'rb').read() == b'MZ2'
    s.undo(check_process=False)
    assert open(dll, 'rb').read() == b'MZ'
    s.undo(check_process=False)
    assert not os.path.exists(dll)


def test_file_the_set_asks_for_becomes_the_sets_own_version(tmp_path, game, data):
    p = tmp_path / 's.json'
    p.write_text(json.dumps({'schema': 1, 'mods': [{'id': 'a', 'name': 'A', 'version': '1.0', 'status': 'install', 'batch': 1,
                 'archive': 'A 500 1.0 2026-12-20T21-54Z x.zip', 'nexus': {'mod_id': 500}}]}))
    import calendar
    f = info_for(b'', date=calendar.timegm((2026, 12, 20, 21, 54, 5, 0, 0, 0)))
    s = Session(game, data, str(p))
    r, = sources.store(s, make_zip(str(tmp_path / 'z.zip'), {'A/Scripts/main.lua': 'x'}), f, [f])
    assert (r['id'], r['version'], r['result']) == ('a', '1.0', 'added') and s.lib.has('a', '1.0') and sources.load(data)['added'] == []


def test_public_data_is_neutral_and_knows_files():
    raw = open(os.path.join(ROOT, 'manifests', 'public.json'), encoding='utf-8').read()
    for word in ('projects', 'archive', 'patch', 'users', ':\\\\'):
        assert word not in raw.lower()
    ms = ModSet.load(os.path.join(ROOT, 'manifests', 'public.json'))
    assert ms.mods == [] and ms.file_compat(223, 726, '0x6b2c0e06')[0] == 'off' and ms.file_compat(1, 2, '0x6B2C0E06') == ('', '')
    assert ms.compat({'id': 'x', 'version': 'y', 'nexus': {'mod_id': 223, 'file_id': 726}}, '0x6B2C0E06')[0] == 'off'


def test_loose_asi_loader():
    assert layout(['version.dll', 'readme.md'])[0] == {'version.dll': 'Vein/Binaries/Win64/version.dll'}


def test_keys_are_only_for_registered_or_test_copies(tmp_path, monkeypatch):
    monkeypatch.setattr(install, 'program_dir', lambda: str(tmp_path))
    assert not nexus.NEXUS_REGISTERED and not nexus.keyed_downloads()
    (tmp_path / 'nexus-testing.txt').write_text('')
    assert nexus.keyed_downloads()
    monkeypatch.setattr(sys, 'frozen', True, raising=False)                      # a built program: the file alone is not enough
    assert not nexus.keyed_downloads()
    monkeypatch.setattr(sys, 'vmm_testing_build', True, raising=False)
    assert nexus.keyed_downloads()
