# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""'Update all' (one list, one plan, one undo; Premium and by hand) and the pictures mods ship of themselves."""
import hashlib, json, os, shutil
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
QtW = pytest.importorskip('PySide6.QtWidgets')
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage
from conftest import make_zip, write
from test_gui import win                                      # noqa: F401
from test_nexus import KEY, info_for, windows
from vmm import gui, gui_nexus, gui_updateall, install, keystore, nexus, sources
from vmm.library import cover_file
from vmm.widgets import art, load_picture

pytestmark = windows
MODS = {'alpha': 601, 'bravo': 602, 'patched': 603, 'resting': 604, 'coded': 605}


def png(w=64, h=36, colour='#ff0000', kind='PNG'):
    im = QImage(w, h, QImage.Format_RGB32)
    im.fill(QColor(colour))
    b = QBuffer()
    b.open(QIODevice.WriteOnly)
    im.save(b, kind)
    return bytes(b.data())


class Site:
    """Nexus as the tests see it: pages, files, and what was fetched."""
    premium, pages, zips, got, broken = True, {}, {}, [], set()

    def __init__(self, key=None):
        self.key = key

    def validate(self):
        return {'name': 'Tess', 'premium': Site.premium}

    def mods(self, ids):
        return {i: Site.pages.get(i) for i in ids}

    def by_md5(self, md5):
        return [k for k, p in Site.zips.items() if hashlib.md5(open(p, 'rb').read()).hexdigest() == md5]

    def download_url(self, mod, fid, key=None, expires=None):
        return mod, fid

    def download(self, url, folder, info, progress=None, resume=False, tag=None):
        if url in Site.broken:
            raise nexus.NexusError('The download broke off.')
        Site.got.append(url)
        progress(1, 1)
        os.makedirs(folder, exist_ok=True)
        p = os.path.join(folder, '%d-%d.zip' % url)
        shutil.copyfile(Site.zips[url], p)
        return {'path': p, 'md5': hashlib.md5(open(p, 'rb').read()).hexdigest(), 'confirmed': True}


@pytest.fixture
def many(win, tmp_path, monkeypatch):                         # noqa: F811
    arch, mods = tmp_path / 'arch', []
    Site.premium, Site.pages, Site.zips, Site.got, Site.broken = True, {}, {}, [], set()
    for name, page in MODS.items():
        old = make_zip(str(arch / (name + '.zip')), {name + '/Scripts/main.lua': 'old'})
        files = {name + '/Scripts/main.lua': 'new ' + name}
        if name == 'coded':
            files[name + '/dlls/main.dll'] = 'MZ'
        Site.zips[page, 9] = make_zip(str(tmp_path / 'site' / (name + '.zip')), files)
        Site.pages[page] = {'name': name.title(), 'files': [
            info_for(b'', mod_id=page, file_id=5, category='OLD_VERSION', bytes=os.path.getsize(old), version='1'),
            info_for(b'', mod_id=page, file_id=9, bytes=os.path.getsize(Site.zips[page, 9]), version='2')]}
        m = {'id': name, 'name': name.title(), 'version': '1', 'status': 'install', 'batch': 1, 'archive': name + '.zip', 'nexus': {'mod_id': page}}
        if name == 'patched':
            m['patches'] = [{'file': 'patched/Scripts/main.lua', 'find': 'old', 'replace': 'fixed'}]
        mods.append(m)
    with open(win.set_path, 'w') as fh:
        json.dump({'schema': 1, 'name': 's', 'archive_dirs': [str(arch)], 'mods': mods}, fh)
    win.open_session()
    win.session.import_ids(['resting'])
    win.refresh()
    win.mods_page.set_checked(set(MODS) - {'resting'})
    win.review_profile()
    monkeypatch.setattr(gui_nexus.NexusTab, 'client_class', Site)
    monkeypatch.setattr(install, 'handler_is_ours', lambda: False)
    win.shown, win.lists = [], []
    real = gui.PlanDialog.__init__

    def seen(self, parent, plan, title='Review changes', intro=''):
        win.shown.append((plan, intro))
        real(self, parent, plan, title, intro)
    monkeypatch.setattr(gui.PlanDialog, '__init__', seen)
    monkeypatch.setattr(gui_updateall.UpdateDialog, 'exec', lambda self: (win.lists.append(self), QtW.QDialog.Accepted)[1])
    t = win.nexus
    t.keyed, t.opened = True, []
    monkeypatch.setattr(t, 'open_url', t.opened.append)
    return t


def accept(win):                                              # noqa: F811
    """The notice at the end of a round leads to the plan."""
    win.msgs[-1][2]['Review and apply']()


def inside(win, name):                                        # noqa: F811
    p = os.path.join(win.game, 'Vein', 'Binaries', 'Win64', 'ue4ss', 'Mods', name, 'Scripts', 'main.lua')
    return open(p).read() if os.path.exists(p) else None


def test_all_in_one_plan_and_one_undo(many, win):             # noqa: F811
    keystore.save(KEY)
    rows = win.hist.rowCount()
    many.buttons['Update all'].click()                        # no check before: it asks Nexus first, by itself
    d = win.lists[0]
    assert {i: b.isChecked() for i, b in d.boxes.items()} == {'alpha': True, 'bravo': True, 'coded': True, 'resting': False}
    text = ' '.join(x.text() for x in d.findChildren(QtW.QLabel))
    assert 'Patched: this mod runs with hand-made fixes' in text and 'one after another' in text and d.ok.text() == 'Update 3 mods'
    assert sorted(Site.got) == [(601, 9), (602, 9), (605, 9)] and win.shown == [] and '3 updates are ready' in win.msgs[-1][1]
    accept(win)
    assert len(win.shown) == 1 and win.hist.rowCount() == rows + 1
    assert [inside(win, n) for n in MODS] == ['new alpha', 'new bravo', 'fixed', None, 'new coded']
    assert many.update_of(win.session.modset.by_id['alpha']) is None and many.buttons['Update all'].text() == 'Update all (1)'
    assert 'up to date' in [many.table.item(i, 5).text() for i in range(5) if many.table.item(i, 0).text() == 'Alpha'][0]
    win.undo_newest()
    assert [inside(win, n) for n in MODS] == ['old', 'old', 'fixed', None, 'old']
    assert {m['version'] for m in win.session.modset.mods} == {'1'} and many.buttons['Update all'].text() == 'Update all (4)'
    many.batch.start()                                        # the files are still there: nothing is fetched twice
    assert len(Site.got) == 3 and inside(win, 'alpha') == 'new alpha'


def test_program_code_can_be_left_out(many, win, monkeypatch):      # noqa: F811
    keystore.save(KEY)
    asked = []
    monkeypatch.setattr(many, 'ask', lambda t: (asked.append(t), 'program code' not in t)[1])
    many.batch.start()
    accept(win)
    assert len(asked) == 1 and 'Coded: main.dll (new)' in asked[0]
    assert inside(win, 'coded') == 'old' and inside(win, 'bravo') == 'new bravo' and 'Coded: holds program code' in win.shown[0][1]
    assert sources.accepted(win.data) == {}


def test_accepted_program_code_is_not_asked_about_again(many, win, monkeypatch):      # noqa: F811
    keystore.save(KEY)
    asked = []
    monkeypatch.setattr(many, 'ask', lambda t: (asked.append(t), True)[1])
    many.batch.start()
    accept(win)
    assert len(asked) == 1 and inside(win, 'coded') == 'new coded' and len(sources.accepted(win.data)) == 1
    win.undo_newest()
    assert inside(win, 'coded') == 'old'
    many.batch.start()
    assert len(asked) == 1 and inside(win, 'coded') == 'new coded'


def test_one_bad_download_does_not_stop_the_rest(many, win):  # noqa: F811
    keystore.save(KEY)
    Site.broken = {(601, 9)}
    make_zip(Site.zips[602, 9], {'readme.txt': 'laid out differently'})
    many.batch.start()
    accept(win)
    assert inside(win, 'alpha') == inside(win, 'bravo') == 'old' and inside(win, 'coded') == 'new coded'
    assert 'Alpha: The download broke off' in win.shown[0][1] and 'Bravo: ' in win.shown[0][1]


def test_a_refused_plan_changes_nothing(many, win, monkeypatch):    # noqa: F811
    keystore.save(KEY)
    monkeypatch.setattr(gui.PlanDialog, 'exec', lambda self: QtW.QDialog.Rejected)
    many.batch.start()
    accept(win)
    assert inside(win, 'alpha') == 'old' and win.session.modset.by_id['alpha']['version'] == '1' and win.session.lib.has('alpha', '2-f9')


def test_mods_that_are_off_only_get_the_choice(many, win, monkeypatch):     # noqa: F811
    keystore.save(KEY)
    monkeypatch.setattr(gui_updateall.UpdateDialog, 'picks', lambda self: ['resting'])
    many.batch.start()
    accept(win)
    assert win.shown == [] and inside(win, 'resting') is None and win.session.modset.by_id['resting']['version'] == '2-f9'
    assert 'switched off' in win.msgs[-1][1]


def test_a_version_known_not_to_work_is_not_ticked(many, win, monkeypatch):   # noqa: F811
    many.check()
    monkeypatch.setattr(type(win.session.modset), 'file_compat', lambda self, m, f, s: ('off', 'x') if (m, f) == (601, 9) else ('', ''))
    r = {r['id']: r for r in many.batch.rows()}
    assert not r['alpha']['tick'] and 'does not work on your VEIN' in r['alpha']['line'] and r['bravo']['tick']


def test_by_hand_one_page_after_the_other(many, win, tmp_path, monkeypatch):    # noqa: F811
    down = tmp_path / 'down'
    down.mkdir()
    monkeypatch.setattr(install, 'downloads_dir', lambda: str(down))
    page = 'https://www.nexusmods.com/vein/mods/%d?tab=files&file_id=9'
    many.batch.start()                                        # no key at all
    q, rows = many.queue, win.downloads.rows
    now = lambda: next((i for i in q.active() if i['state'] == 'browser'), {}).get('mod')
    assert many.opened == [page % 601] and now() == 'Alpha' and [i['state'] for i in q.active()] == ['browser', 'queued', 'queued']
    assert 'Manual download' in ' '.join(x.text() for x in win.lists[0].findChildren(QtW.QLabel)) and win.pages.currentWidget() is win.downloads
    assert 'Manual download' in rows[q.active()[0]['id']].words.text() and rows[q.active()[0]['id']].buttons['pause'].isHidden()

    def lands(name, blob):
        write(str(down / name), blob)
        many.check_downloads()                                # seen once, then the same size twice: finished
        many.check_downloads()
    size = Site.pages[601]['files'][1]['bytes']
    lands('wrong.zip', b'PK\x03\x04' + b'x' * (size - 4))     # the right size, other content
    assert 'does not know its content' in win.msgs[-1][1] and now() == 'Alpha'
    said = len(win.msgs)
    many.check_downloads()
    assert len(win.msgs) == said                              # said once, and not looked at again
    lands('a.zip', open(Site.zips[601, 9], 'rb').read())
    assert win.msgs[said:] == []                              # a good file needs no words, it just goes on
    assert many.opened[-1] == page % 602 and now() == 'Bravo' and inside(win, 'alpha') == 'old' and win.shown == []
    skip = rows[next(i['id'] for i in q.active() if i['mod'] == 'Bravo')].buttons['cancel']
    assert skip.text() == 'Skip this one'
    skip.click()
    assert many.opened[-1] == page % 605
    lands('c.zip', open(Site.zips[605, 9], 'rb').read())
    assert now() is None and '2 updates are ready' in win.msgs[-1][1] and 'Bravo: skipped' in win.msgs[-1][1]
    accept(win)
    assert len(win.shown) == 1 and 'Bravo: skipped' in win.shown[0][1]
    assert [inside(win, n) for n in ('alpha', 'bravo', 'coded')] == ['new alpha', 'old', 'new coded'] and Site.got == []


def test_cancel_all_opens_no_more_pages(many, win, tmp_path, monkeypatch):      # noqa: F811
    monkeypatch.setattr(install, 'downloads_dir', lambda: str(tmp_path))
    many.batch.start()
    win.downloads.b_cancel.click()
    assert len(many.opened) == 1 and many.queue.active() == [] and win.shown == [] and 'Nothing was updated' in win.msgs[-1][1]
    many.batch.start()
    assert many.queue.active()[0]['mod'] == 'Alpha' and len(many.opened) == 2


def test_the_rows_are_whole_with_big_text(many, win):         # noqa: F811
    from PySide6.QtWidgets import QApplication
    win.resize(1366, 768)
    win.show()
    win.set_look(size=175)
    many.batch.start()
    for _ in range(20):                                       # layouts settle over a few turns
        QApplication.processEvents()
    cut = [x.text() for row in win.downloads.rows.values() for k in (QtW.QPushButton, QtW.QLabel) for x in row.findChildren(k) if x.isVisible()
           and x.height() < (x.heightForWidth(x.width()) if x.hasHeightForWidth() else x.minimumSizeHint().height())]
    from vmm import look
    win.set_look(**look.DEFAULT)
    assert win.downloads.rows and cut == [] and win.height() == 768


def test_nothing_to_update_names_what_stays(many, win):       # noqa: F811
    for p in Site.pages.values():
        p['files'] = p['files'][:1]
    many.batch.start()
    assert win.lists == [] and win.msgs[-1][1] == 'Nothing to update.'


# ------------------------------------------------------------------ pictures
def test_which_file_is_the_cover():
    def pick(*files, un=()):
        return cover_file(dict.fromkeys(files), un)
    assert pick('M/Scripts/main.lua', 'M/cover.png') == 'M/cover.png'
    assert pick('M/Scripts/main.lua', 'M/textures/icon.png', 'M/shot3.png') is None       # used inside the game, or just a picture
    assert pick('M/Scripts/main.lua', un=('icon.PNG', 'M/M.jpg')) == 'icon.PNG'
    assert pick('Thing_P.pak', un=('thing_p.png', 'readme.png')) == 'thing_p.png'
    assert pick('M/Scripts/main.lua', un=('other/cover.png', 'cover.svg', 'cover.ico')) is None


def test_only_real_small_pictures_are_read(win, tmp_path):    # noqa: F811
    def made(name, blob):
        write(str(tmp_path / name), blob)
        return load_picture(str(tmp_path / name))
    assert (made('a.png', png(1280, 720)).width(), made('b.png', png(kind='JPG')).height()) == (640, 36)      # told by content, not name
    assert made('c.png', b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>').isNull()
    assert made('d.png', png()[:40]).isNull() and load_picture(str(tmp_path / 'none.png')).isNull()
    assert made('e.png', b'\x89PNG\r\n\x1a\n' + bytes.fromhex('0000000d49484452000186a0000186a00802000000') + b'\0' * 40).isNull()


def test_a_shipped_cover_comes_before_ours(win, tmp_path, monkeypatch):    # noqa: F811
    red, blue = png(), png(colour='#0000ff')
    make_zip(str(tmp_path / 'arch' / 'h.zip'), {'A/Scripts/main.lua': 'x', 'A/cover.png': red, 'B/Scripts/main.lua': 'x', 'B/cover.png': blue})
    d = json.load(open(win.set_path))
    d['mods'][0].update(include=['B/*'], nexus={'mod_id': 600})
    with open(win.set_path, 'w') as fh:
        json.dump(d, fh)
    win.open_session()
    win.session.import_ids(['homestead', 'pk'])
    win.refresh()
    m, pk = win.session.modset.mods
    pm = win.cover_of(m)
    assert pm.toImage().pixelColor(5, 5).name() == '#0000ff' and win.cover_of(pk) is None       # only the part that is used
    used = []
    from vmm import gui_mods
    monkeypatch.setattr(gui_mods.Picture, 'show_picture', lambda self, p, whole=False: used.append((p, whole)))
    win.mods_page.show_mod(win.mods_page.item('homestead'))
    win.mods_page.show_mod(win.mods_page.item('pk'))
    assert used[0] == (pm, True) and used[1] == (art('group-other'), False)
    assert win.browse.picture_of(600) is pm                   # Discover: until the page's own picture is there
    win.browse.images['u'] = other = load_picture(str(tmp_path / 'none.png'))
    assert win.browse.picture_of(600, 'u') is other
