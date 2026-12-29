# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""What 0.5.0 added around the mods: files and overlaps, the key map, lists as codes, the copy before playing, and the pages and notices for them."""
import base64, json, os, zlib
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
QtW = pytest.importorskip('PySide6.QtWidgets')
from PySide6.QtCore import QPoint
from conftest import make_zip
from test_gui import win                                      # noqa: F401
from test_saves import fake_save
from test_updateall import many, Site                         # noqa: F401
from test_nexus import KEY
from vmm import extras, keystore, saves
from vmm.session import Session


@pytest.fixture
def ses(tmp_path, game, data):
    arch, F = tmp_path / 'a', 'Vein/Binaries/Win64/ue4ss/Mods/'
    make_zip(str(arch / 'one.zip'), {'Shared/Scripts/main.lua': 'one', 'Shared/one.lua': '1'})
    make_zip(str(arch / 'two.zip'), {'Shared/Scripts/main.lua': 'two'})
    make_zip(str(arch / 'three.zip'), {'Alone/Scripts/main.lua': 'three'})
    mods = [{'id': i, 'name': i.title(), 'version': '1', 'status': 'install', 'batch': 1, 'archive': i + '.zip', 'keys': k, 'nexus': n} for i, k, n in (
        ('one', ['F7'], {'mod_id': 801, 'file_id': 11}), ('two', ['F7', 'F9'], {'mod_id': 802}), ('three', [], None))]
    for m in mods:
        if not m['nexus']:
            del m['nexus']
    (tmp_path / 's.json').write_text(json.dumps({'schema': 1, 'name': 's', 'archive_dirs': [str(arch)], 'mods': mods}))
    s = Session(game, data, str(tmp_path / 's.json'))
    s.import_ids(['one', 'two', 'three'])
    s.shared = F + 'Shared/Scripts/main.lua'
    return s


# ------------------------------------------------------------------ whose file is in the game
def test_files_name_the_mod_that_wins(ses):
    one, two = (extras.files_of(ses, i, ['one', 'two', 'three']) for i in ('one', 'two'))
    assert one[0][:2] == (ses.shared, 'Two wins here') and one[0][2] == 'warn' and one[1][1:] == ('', None) and len(one) == 2
    assert two == [(ses.shared, 'Used instead of the one from One', 'info')]
    assert extras.files_of(ses, 'three', ['one', 'three'])[0][1:] == ('', None)
    p = ses.plan_profile(['one', 'two', 'three'])             # and the game really gets that one
    ses.apply(p, p.hash(), ['one', 'two', 'three'], check_process=False)
    assert open(os.path.join(ses.game, *ses.shared.split('/'))).read() == 'two'


def test_files_of_a_mod_that_is_off_say_what_would_happen(ses):
    assert extras.files_of(ses, 'one', ['two']) [0][1] == 'Two wins here'
    assert extras.files_of(ses, 'two', ['one'])[0][1] == 'Used instead of the one from One'


# ------------------------------------------------------------------ keys
def test_key_map(ses):
    rows = {r[0]: r[1:] for r in extras.key_map(ses, ['one', 'two'])}
    assert rows['F7'] == (['One', 'Two'], True) and rows['F9'][0][0] == 'Two'
    assert 'F7' in rows and not {k for k, r in rows.items() if r[1]} - {'F7', 'F9'}
    assert extras.key_map(ses, ['one', 'two'])[0][2] is True  # clashes come first
    scan = {'mods': [{'name': 'Shared', 'on': True, 'keys': ['F6']}, {'name': 'Resting', 'on': False, 'keys': ['F10']}]}
    rows = {r[0]: r[1] for r in extras.key_map(ses, ['one', 'two'], scan, {'one': ['Shared']})}
    assert rows['F6'][0] == 'One' and 'F10' not in rows and 'One' not in rows.get('F7', [])      # the real file counts, not the list
    free = extras.free_keys(extras.key_map(ses, ['one', 'two']))
    assert free and not {extras.plain_key(k) for k in free} & {'F7', 'F9', 'B', 'F5'}


# ------------------------------------------------------------------ a list as a code
def test_code_there_and_back(ses):
    code = extras.share_code(ses, 'Winter', ['one', 'three'])
    name, rows = extras.read_code('take this:\n' + code[:30] + '\n  ' + code[30:] + '\n')
    assert name == 'Winter' and [(r['name'], r['mod_id'], r['file_id']) for r in rows] == [('One', 801, 11), ('Three', 0, 0)]
    raw = zlib.decompress(base64.urlsafe_b64decode(code[5:] + '=' * (-len(code[5:]) % 4))).decode()
    assert os.path.basename(ses.game) not in raw and 'zip' not in raw and set(json.loads(raw)) == {'n', 'm'}
    assert extras.match(ses, rows) == (['one', 'three'], [])
    other = [dict(rows[0], mod_id=999, name='Other'), dict(rows[1], name='three')]
    assert extras.match(ses, other) == (['three'], [other[0]])


def pack(d, raw=False):
    return extras.SIGN + base64.urlsafe_b64encode(zlib.compress(d if raw else json.dumps(d).encode())).decode().rstrip('=')


@pytest.mark.parametrize('bad', [
    '', None, 'hello', 'LVM1.', 'LVM1.!!!!', 'LVM1.AAAA', pack(b'x' * (3 << 20), True), pack(b'[' * 200000, True), pack([]), pack({'n': 'x'}), pack({'n': 'x', 'm': []}),
    pack({'n': 1, 'm': [['a', 1, 1, '1']]}), pack({'n': 'x', 'm': [['a', 1, 1]]}), pack({'n': 'x', 'm': [['a', -1, 1, '1']]}), pack({'n': 'x', 'm': [['a', True, 1, '1']]}),
    pack({'n': 'x', 'm': [['a', 1.5, 1, '1']]}), pack({'n': 'x', 'm': [['a', 1, '../x', '1']]}), pack({'n': 'x', 'm': [['a', 1, 1, '1']] * 401}),
    pack({'n': 'x', 'm': [['a', 1, 1, '1']]})[:-9], 'LVM1.' + 'A' * 200000], ids=range(20))
def test_broken_and_hostile_codes_are_refused(bad):
    with pytest.raises(extras.CodeError):
        extras.read_code(bad)


def test_text_in_a_code_is_only_text():
    name, rows = extras.read_code(pack({'n': 'a\u202e\nb' + 'x' * 200, 'm': [['<b>Big</b>\x00\u200bmod' + 'y' * 200, 5, 6, '1\n2']]}))
    assert name.startswith('a bx') and len(name) == 60 and len(rows[0]['name']) == 80 and rows[0]['version'] == '1 2'
    assert not set(name + rows[0]['name']) & set('\u202e\u200b\x00\n')


# ------------------------------------------------------------------ the copy before playing
def test_copy_before_play_keeps_three_and_only_its_own(tmp_path, data, monkeypatch):
    folder = tmp_path / 'saves'
    monkeypatch.setattr(saves, 'save_dir', lambda: str(folder))
    assert extras.copy_before_play(data) is None              # no saves yet
    clock = iter(range(100, 200))
    monkeypatch.setattr(saves, 'file_stamp', lambda: '20261226-100%d' % next(clock))
    for n in ('1', '2', 'Autosave_1', 'Autosave_2'):
        fake_save(str(folder / (n + '.vns')), n)
        os.utime(folder / (n + '.vns'), (1000 + len(n), 1000 + len(n)))
    os.utime(folder / '2.vns', (5000, 5000))
    os.utime(folder / 'Autosave_1.vns', (4000, 4000))
    by_hand = saves.backup(data, [str(folder / '1.vns')], 'mine')
    first = extras.copy_before_play(data)
    assert sorted(os.listdir(first)) == ['2.vns', 'Autosave_1.vns']
    assert extras.copy_before_play(data) is None              # nothing new since
    made = [first]
    for n in range(4):
        os.utime(folder / '2.vns', (6000 + n, 6000 + n))
        made.append(extras.copy_before_play(data))
    assert [os.path.isdir(p) for p in made] == [False, False, True, True, True] and os.path.isdir(by_hand)
    assert len(saves.backups(data)) == 4 and len(os.listdir(folder)) == 4


def test_two_copies_in_one_second_do_not_share_a_folder(tmp_path, data, monkeypatch):
    monkeypatch.setattr(saves, 'file_stamp', lambda: '20261226-100000')
    fake_save(str(tmp_path / '1.vns'))
    a, b = (saves.backup(data, [str(tmp_path / '1.vns')], extras.BEFORE) for _ in range(2))
    assert a != b and os.listdir(a) == os.listdir(b) == ['1.vns']


def test_run_words():
    r = {'vein_log_time': 1, 'ue4ss_log_time': 1, 'started': {'a': 'Lua', 'b': 'Lua'}, 'lua_errors': {}, 'outcome': 'exit', 'suspects': [], 'ue4ss_fatal': None, 'ue4ss_up': True}
    assert extras.run_words(r) == ('VEIN closed normally. 2 mods started, no errors.', 'good')
    assert extras.run_words(dict(r, outcome='crash', suspects=[('a', 'it was in the crash log.')]))[0].endswith('First suspect: a: it was in the crash log.')
    assert 'most from b' in extras.run_words(dict(r, lua_errors={'a': 1, 'b': 5}))[0] and extras.run_words(dict(r, outcome='cut-off'))[1] == 'warn'


# ------------------------------------------------------------------ in the window
def texts(w):
    return ' | '.join(x.text() for x in w.findChildren(QtW.QLabel) if not x.isHidden())


def test_a_code_from_a_friend_gets_what_is_missing(many, win, monkeypatch):      # noqa: F811
    keystore.save(KEY)
    seen = []
    monkeypatch.setattr(QtW.QDialog, 'open', lambda self: seen.append(self))
    win.share_list()
    code = seen[-1].code.toPlainText()
    assert code.startswith('LVM1.') and extras.read_code(code)[1][0]['name'] == 'Alpha'
    Site.pages[650] = {'name': 'Echo', 'files': [dict(Site.pages[601]['files'][1], mod_id=650, name='Echo')]}
    Site.zips[650, 9] = make_zip(str(win.data.file('echo.zip')), {'Echo/Scripts/main.lua': 'echo'})
    Site.pages[650]['files'][0]['bytes'] = os.path.getsize(Site.zips[650, 9])
    win.open_code(pack({'n': 'Friends', 'm': [['Alpha', 601, 5, '1'], ['Echo', 650, 9, '2'], ['Home made', 0, 0, '']]}))
    d = seen[-1]
    assert '3 mods. You have 1; 2 missing.' in texts(d) and 'ask your friend' in texts(d) and Site.got == []      # looking fetches nothing
    next(b for b in d.findChildren(QtW.QPushButton) if b.text() == 'Get the missing mod').click()
    assert Site.got == [(650, 9)] and 'echo' in win.session.modset.by_id and 'echo' not in win.mods_page.on_ids()
    words = next(k for k in win.msgs[-1][2] if k.startswith('Switch'))
    win.msgs[-1][2][words]()
    assert 'echo' in win.mods_page.on_ids()
    win.open_code('LVM1.nonsense')
    assert win.msgs[-1][0] == 'warn' and 'damaged' in win.msgs[-1][1]


def test_profiles_can_be_renamed_and_deleted(win, monkeypatch):      # noqa: F811
    win.mods_page.set_checked({'homestead'})
    for old, new in ((None, 'Base'), ('Base', 'Winter')):
        monkeypatch.setattr(QtW.QInputDialog, 'getText', staticmethod(lambda *a, new=new, **k: (new, True)))
        win.save_profile() if old is None else win.rename_profile()
    assert win.session.profiles() == ['Winter'] and win.chosen_profile() == 'Winter' and win.session.load_named_profile('Winter') == ['homestead']
    win.session.save_named_profile('Base', ['pk'])
    monkeypatch.setattr(QtW.QInputDialog, 'getText', staticmethod(lambda *a, **k: ('base', True)))
    win.rename_profile()
    assert 'already' in win.msgs[-1][1] and sorted(win.session.profiles()) == ['Base', 'Winter']
    win.delete_profile()
    assert win.session.profiles() == ['Base']


def test_playing_copies_the_newest_save_first(win, tmp_path, monkeypatch):      # noqa: F811
    folder = tmp_path / 'saves'
    fake_save(str(folder / '1.vns'))
    monkeypatch.setattr(saves, 'save_dir', lambda: str(folder))
    win.start_game()
    assert win.msgs[-1][:2] == ('start', 'steam://run/1857950') and len(saves.backups(win.data)) == 1
    box = win.pages.page('Options').copy
    assert box.isChecked()
    box.click()
    os.utime(folder / '1.vns', (1, 1))
    win.start_game()
    assert win.data.settings()['copy_saves'] is False and len(saves.backups(win.data)) == 1


def test_history_line_by_line(win, tmp_path):                  # noqa: F811
    page, q = win.downloads, win.nexus.queue
    q.record('Homestead', '1', [{'id': 'homestead', 'version': '1'}], size=2048)
    q.record('Lost', '3', [{'id': 'lost', 'version': '3'}])
    bad = q.record('Broken', state='failed', note='No answer.', info={'mod_id': 1}, mod_id=1, file_id=2)
    win.session.import_ids(['homestead'])
    page.fill_history()
    now = {page.table.item(r, 0).text(): page.table.item(r, 4).text() for r in range(page.table.rowCount())}
    assert now == {'Homestead': 'In your list, switched off', 'Lost': 'No longer in the library', 'Broken': 'Failed: No answer.'}
    page.search.setText('home')
    assert page.table.rowCount() == 1 and page.b_main.text() == 'Switch it on' and page.b_main.isEnabled()
    page.main_action()
    assert win.mods_page.on_ids() == {'homestead'} and win.pages.currentWidget() is win.mods_page
    page.fill_history()
    assert page.b_main.text() == 'Review and apply'
    page.main_action()
    page.fill_history()
    assert page.table.item(0, 4).text() == 'In the game' and not page.b_main.isEnabled()
    page.search.setText('broken')
    page.menu(page.table.visualItemRect(page.table.item(0, 0)).center())
    assert [a.text() for a in page._menu.actions()] == ['Try again', 'Mod page', 'Remove from the history']
    page._menu.close()
    page.act('forget')
    page.fill_history()
    assert q.get(bad['id']) is None and page.table.rowCount() == 0
    page.clear_history()
    assert q.history() == [] and win.session.lib.has('homestead', '1')


def test_clean_up_goes_to_the_recycle_bin(win, monkeypatch):   # noqa: F811
    from vmm import gui_downloads
    page, inbox, gone = win.downloads, win.nexus.queue.inbox, []
    os.makedirs(inbox, exist_ok=True)
    for n in ('a.zip', 'b.zip'):
        open(os.path.join(inbox, n), 'wb').write(b'x' * 100)
    monkeypatch.setattr(gui_downloads, 'to_bin', lambda path: gone.append(path) or True)
    win.session.lib.import_archive(make_zip(os.path.join(inbox, 'a.zip'), {'A/Scripts/main.lua': 'a'}), 'a', '1')
    page.fill_history()
    assert '2' in page.saved.text() and page.b_clean.isEnabled()
    page.clean_up()
    assert [os.path.basename(p) for p in gone] == ['a.zip'] and len(os.listdir(inbox)) == 2      # only the bin takes them


def test_home_names_the_next_step(win):                        # noqa: F811
    h = win.home
    h.fill()
    assert h.head.text() == 'Ready, without mods' and '0 on, 2 off' in h.tiles['My mods'].text()
    win.mods_page.turn_on(['homestead'])
    h.fill()
    assert h.head.text() == '1 change waiting' and [b.text() for b in h.state.findChildren(QtW.QPushButton) if not b.isHidden()][0] == 'Review and apply'
    b = h.acts.itemAt(0).widget()
    win.refresh()
    assert h.acts.itemAt(0).widget() is b                     # nothing changed: the button, and the focus on it, stay
    win.review_profile()
    h.fill()
    assert h.head.text() != '1 change waiting' and '1 on, 1 off' in h.tiles['My mods'].text()
    win.was_running = True
    h.fill()
    assert h.head.text() == 'VEIN is running'
    win.was_running = False


def test_notices_stay_in_the_list(win):                        # noqa: F811
    n, hit = win.notices, []
    n.clear()
    for i in range(6):
        n.add('Number %d' % i, 'info', [('Do it', lambda i=i: hit.append(i))])
    assert len(n.all) == 6 and n.unread == 6 and 0 < len(n.cards) < 6
    card = n.cards[-1]
    assert card.accessibleName() == 'Number 5'
    next(b for b in card.findChildren(QtW.QPushButton) if b.text() == 'Do it').click()
    assert hit == [5] and card not in n.cards and n.unread == 5
    n.open_list(win.btn_bell)
    assert 'Number 0' in texts(n.popup) and n.unread == 0
    n.popup.close()


def test_right_click_on_a_mod_and_on_a_group(win):             # noqa: F811
    win.show()
    page = win.mods_page
    win.open_page('My mods')
    it = page.item('homestead')
    page.menu(page.list.visualItemRect(it).center())
    acts = {a.text(): a for a in page._menu.actions() if a.text()}
    assert 'Switch on' in acts
    page._menu.close()
    acts['Switch on'].trigger()
    assert page.on_ids() == {'homestead'}
    page.menu(page.list.visualItemRect(page.item('homestead').parent()).center())
    acts = {a.text(): a for a in page._menu.actions() if a.text()}
    page._menu.close()
    acts['Switch all of these off'].trigger()
    assert page.on_ids() == set()
    page.menu(QPoint(-5, -5))                                  # the menu key: the chosen line
    page._menu.close()
    win.hide()


def test_keys_page(win):                                       # noqa: F811
    k = win.tune.keys
    k.fill()
    n = k.table.rowCount()
    k.search.setText('flashlight')
    assert n > 5 and k.table.rowCount() == 1 and 'Free keys' in k.free.text()


def test_the_guard_sees_errors_in_button_functions(win, no_hidden_errors):      # noqa: F811
    from vmm.widgets import button
    button('x', lambda: 1 / 0).click()
    assert 'ZeroDivisionError' in no_hidden_errors[0]
    no_hidden_errors.clear()


def test_discover_shows_what_is_on_its_way(win):              # noqa: F811
    from vmm.gui_browse import ROLE_ID
    from vmm.widgets import label                             # noqa: F401
    b, q = win.browse, win.nexus.queue
    hit = {'mod_id': 910, 'name': 'Rope', 'version': '1', 'summary': '', 'author': 'A', 'updated': '2026-12-20', 'created': '2026-12-01', 'downloads': 1, 'endorsed': 1,
           'adult': False, 'thumb': ''}
    b.hits = [hit]
    b.list.clear()
    b.list.addItem('')
    q.held = 1
    i = q.add({'mod_id': 910, 'file_id': 1, 'name': 'Rope', 'version': '1', 'bytes': 1000, 'scan': 'VERIFIED'})
    said = []
    for state, done in (('queued', 0), ('running', 0), ('running', 250), ('paused', 250), ('checking', 1000)):
        i.update(state=state, done=done)
        win.nexus.heard(i['id'])
        said.append(b.list.item(0).data(ROLE_ID)['button'])
    assert said == ['In line', 'Starting', '25%', 'Paused', 'Unpacking']
    q.cancel_one(i)
    win.nexus.heard(i['id'])
    assert b.list.item(0).data(ROLE_ID)['button'] == 'Get'


def test_home_is_whole_right_after_a_change(win):             # noqa: F811
    from PySide6.QtWidgets import QApplication
    win.show()
    win.open_page('Home')
    win.mods_page.turn_on(['homestead'])
    win.open_page('Home')
    win.nexus.queue.record('Homestead', '1', [{'id': 'homestead', 'version': '1'}])
    win.home.fill()
    for _ in range(3):
        QApplication.processEvents()
    h = win.home
    shown = [lay.itemAt(i).widget() for lay in (h.acts, h.fresh.rows, h.last.rows) for i in range(lay.count())]
    assert len(shown) >= 5 and all(w.isVisible() for w in shown if w)
    win.hide()


def test_the_paused_notice_goes_when_all_go_on(win):          # noqa: F811
    q = win.nexus.queue
    q.held = 1
    i = q.add({'mod_id': 911, 'file_id': 1, 'name': 'Rope', 'version': '1', 'bytes': 1000, 'scan': 'VERIFIED'})
    q.pause(i['id'])
    win.paused_note = win.notices.add('1 download is paused.', 'info', [('Go on', q.resume_all)], True)
    win.nexus.heard(i['id'])
    assert len(win.notices.cards) == 1
    q.resume(i['id'])
    win.nexus.heard(i['id'])
    assert win.notices.cards == [] and win.paused_note is None
