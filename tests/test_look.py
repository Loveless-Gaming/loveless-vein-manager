# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading and looks: contrast, sizes, groups, waiting changes, cards and filters."""
import itertools, json, os
import pytest
QtW = pytest.importorskip('PySide6.QtWidgets')
from PySide6.QtCore import Qt
from conftest import ROOT
from test_gui import batch, win                              # noqa: F401
from test_browse import tab                                  # noqa: F401
from vmm import groups, icons, known, look, theme
from vmm.widgets import ROLE_ID, TONE, Flow, art


def light(c):
    v = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in v)
    return .2126 * r + .7152 * g + .0722 * b


def ratio(a, b):
    a, b = sorted((light(a), light(b)), reverse=True)
    return (a + .05) / (b + .05)


@pytest.mark.parametrize('name,safe', itertools.product(('night', 'day', 'contrast'), (False, True)))
def test_everything_is_readable(name, safe):
    """WCAG 2.2 AA: text 4.5 to 1, edges of controls 3 to 1; high contrast reaches 7 to 1."""
    c = theme.colours(dict(look.DEFAULT, theme=name, safe_colours=safe))
    least = 7 if name == 'contrast' else 4.5
    for text in ('BONE', 'ASH', 'GOOD', 'WARN', 'BAD', 'INFO'):
        for back in ('NIGHT', 'SLATE', 'BAND', 'PICK'):
            assert ratio(c[text], c[back]) >= least, (name, text, back)
    for back in ('RAISED', 'HOVER'):
        assert ratio(c['BONE'], c[back]) >= 4.5
    assert ratio(c['INK'], c['EMBER']) >= 4.5 and ratio(c['INK'], c['EMBER2']) >= 4.5
    assert ratio(c['NIGHT'], c['AMBER']) >= 4.5               # the sign on a switch or tick that is on
    for edge in ('EDGE', 'AMBER', 'REDHI'):                   # EMBER is no edge: only a surface with INK on it (see the next test)
        assert ratio(c[edge], c['SLATE']) >= 3 and ratio(c[edge], c['NIGHT']) >= 3, (name, edge)


def test_red_is_only_a_surface():
    """The site's red is too dark on the teal for a line or a sign: the style sheet and the painted parts only fill with it."""
    import re
    assert not re.findall(r'(?<!background: )%\(EMBER2?\)s', theme.CSS)
    for f in os.listdir(os.path.join(ROOT, 'vmm')):
        if f.endswith('.py') and f != 'theme.py':
            for line in open(os.path.join(ROOT, 'vmm', f), encoding='utf-8'):
                assert 'EMBER' not in line or 'raised(p, by' in line, (f, line)


def test_every_state_has_its_own_sign():
    assert len({sign for _, sign in TONE.values()}) == len(TONE)


def test_look_is_kept_and_odd_values_are_dropped(data):
    look.save(data, dict(look.DEFAULT, size=150, bold=True))
    assert data.settings()['look'] == {'size': 150, 'bold': True} and look.load(data)['size'] == 150
    s = data.settings()
    s['look'] = {'size': 9000, 'theme': 'pink', 'bold': 'yes', 'x': 1}
    data.save_settings(s)
    assert look.load(data) == look.DEFAULT
    look.save(data, look.DEFAULT)
    assert 'look' not in data.settings()


def test_look_changes_live(win):                              # noqa: F811
    h = win.mods_page.list.sizeHintForRow(0)
    win.set_look(size=175, theme='contrast', roomy=True, safe_colours=True, clear_font=True, art=False)
    assert theme.SCALE == 1.75 and theme.NIGHT == '#000000' and not theme.ART
    assert win.mods_page.list.sizeHintForRow(0) > h
    win.set_look(**look.DEFAULT)
    assert theme.SCALE == 1 and look.load(win.data) == look.DEFAULT


def test_every_picture_and_icon_is_there():
    app = QtW.QApplication.instance() or QtW.QApplication([])     # pictures need one
    assert app
    want = {'group-' + p for p in groups.PICTURE.values()} | {'group-other', 'hero', 'mods', 'discover', 'updates', 'health', 'saves', 'history',
                                                              'tune', 'options', 'advanced'}
    assert not [w for w in want if art(w).isNull()]
    assert set(groups.ORDER) - {groups.OTHER, groups.ASIDE, 'Languages'} <= set(groups.PICTURE)
    for n in ('mods', 'discover', 'updates', 'health', 'saves', 'history', 'tune', 'options', 'advanced', 'play', 'home', 'downloads', 'bell'):
        assert not icons.icon(n, '#ffffff', 16).isNull()
    size = sum(os.path.getsize(os.path.join(ROOT, 'assets', 'art', f)) for f in os.listdir(os.path.join(ROOT, 'assets', 'art')))
    assert size < 3_000_000


def test_groups_and_keys():
    assert groups.guess('UE4SS ( VEIN )') == groups.LOADER and groups.guess('Better Storage') == 'Building and storage'
    assert groups.guess('Something', 'needs UE4SS to work') == groups.OTHER
    assert groups.group_of({'name': 'x', 'status': 'skip'}) == groups.ASIDE
    assert groups.group_of({'name': 'Gun', 'status': 'install'}, 'Vehicles') == 'Vehicles'
    assert groups.keys_text(['Z (was L)', 'Q (hold)', 'CTRL+F6']) == ['Z', 'Hold Q', 'Ctrl+F6']


def test_known_names_are_ours_and_neutral(data):
    raw = open(os.path.join(ROOT, 'manifests', 'known.json'), encoding='utf-8').read()
    json.loads(raw)
    for word in ('projects', 'users', ':\\\\'):
        assert word not in raw.lower()
    assert known.by_page(236)['group'] == groups.LOADER and known.by_page(999999) == {}
    known.set_mine(data, 'a', note='hi', group='Vehicles')
    assert known.mine(data, 'a') == {'note': 'hi', 'group': 'Vehicles'}
    known.set_mine(data, 'a', note='', group='')
    assert 'mods' not in data.settings()


def test_flipping_waits_for_the_review(win, game):            # noqa: F811
    page = win.mods_page
    before = sorted(os.path.join(r, f) for r, _, fs in os.walk(game) for f in fs)
    it = page.item('homestead')
    it.setCheckState(0, Qt.Checked)
    page.flipped(it, True)
    assert page.pending == {'homestead': True} and page.count.text() == '1 change waiting' and page.apply.text() == 'Review and apply'
    assert sorted(os.path.join(r, f) for r, _, fs in os.walk(game) for f in fs) == before
    page.drop_changes()
    assert not page.pending and page.item('homestead').checkState(0) == Qt.Unchecked
    batch(win, 1)
    win.review_profile()
    assert page.on_ids() == {'homestead'} and not page.pending


def test_a_needed_mod_comes_along(win, monkeypatch):          # noqa: F811
    page = win.mods_page
    monkeypatch.setattr(page, 'needs', lambda m: [('Pak', 'pk')] if m['id'] == 'homestead' else [])
    it = page.item('homestead')
    it.setCheckState(0, Qt.Checked)
    page.flipped(it, True)
    assert page.pending == {'homestead': True, 'pk': True} and 'switched on too' in win.statusBar().currentMessage()
    it.setCheckState(0, Qt.Checked)
    page.item('pk').setCheckState(0, Qt.Unchecked)
    page.flipped(page.item('pk'), False)
    assert 'need Pak' in win.statusBar().currentMessage()


def test_cards_and_filters(tab, win):                         # noqa: F811
    win.pages.setCurrentWidget(tab)
    first = [tab.list.item(i).data(ROLE_ID) for i in range(tab.list.count())]
    assert all(d['button'] == 'Get' and d['state'] == 'Not tested yet' for d in first)
    tab.show_boxes['works'].setChecked(True)
    tab.filtered()
    assert tab.list.count() == 0 and 'fewer filters' in tab.count.text() and tab.filter_btn.text() == 'Filters (1)'
    tab.clear_filters()
    assert tab.list.count() == len(first) and tab.filter_btn.text() == 'Filters'


def test_get_on_a_card_opens_the_file_page(tab, win):         # noqa: F811
    win.pages.setCurrentWidget(tab)
    tab.card_button(0)
    assert win.opened == ['https://www.nexusmods.com/vein/mods/600?tab=files&file_id=9'] and win.nexus.queue.of(600)['state'] == 'browser'


def test_button_rows_wrap():
    app = QtW.QApplication.instance() or QtW.QApplication([])
    w = QtW.QWidget()
    f = Flow()
    w.setLayout(f)
    for i in range(6):
        f.addWidget(QtW.QPushButton('A button %d' % i))
    assert f.heightForWidth(2000) < f.heightForWidth(200) and app


def test_keyboard_alone_is_enough(tab, win):                  # noqa: F811
    from PySide6.QtTest import QTest
    win.show()
    page, lst = win.mods_page, win.mods_page.list
    win.pages.setCurrentWidget(page)
    lst.setCurrentItem(page.item('homestead'), 1)
    lst.setFocus()
    QTest.keyClick(lst, Qt.Key_Space)
    assert page.pending == {'homestead': True}
    QTest.keyClick(lst, Qt.Key_Space)
    assert page.pending == {}
    win.open_page('Discover')
    tab.list.setFocus()
    QTest.keyClick(tab.list, Qt.Key_Home)
    QTest.keyClick(tab.list, Qt.Key_Right)
    assert tab.list.currentRow() == 1 and not tab.side.isHidden() and tab.page
    w, seen = tab.list, []
    for _ in range(60):                                       # Tab from the cards reaches the button that gets the mod
        w = w.nextInFocusChain()
        seen.append(w)
    assert tab.get_btn in seen and tab.get_btn.focusPolicy() & Qt.TabFocus


def test_things_have_spoken_names(tab, win):                  # noqa: F811
    from PySide6.QtGui import QAccessible
    win.show()
    win.pages.setCurrentWidget(tab)
    bad = []
    for kind in (QtW.QPushButton, QtW.QToolButton, QtW.QCheckBox, QtW.QComboBox, QtW.QLineEdit, QtW.QTreeWidget, QtW.QListWidget, QtW.QTableWidget,
                 QtW.QPlainTextEdit):
        for w in win.findChildren(kind):
            if w.objectName().startswith('qt_') or isinstance(w.parent(), (QtW.QAbstractSpinBox, QtW.QComboBox, QtW.QTabBar, QtW.QLineEdit)):
                continue
            i = QAccessible.queryAccessibleInterface(w)
            if not i.text(QAccessible.Name).strip():
                p, page = w, ''
                while p:
                    page, p = page + '<' + type(p).__name__, p.parentWidget()
                bad.append(page)
    assert not bad, '\n'.join(bad)
    assert 'downloads' in tab.list.item(0).text()
    assert win.mods_page.item('homestead').data(0, Qt.AccessibleTextRole) == 'Homestead, off'


@pytest.mark.parametrize('size,every', ((100, False), (150, False), (175, False), (175, True)))
def test_buttons_are_never_cut(win, size, every):             # noqa: F811
    win.set_look(size=size, bold=every, clear_font=every, roomy=every)
    win.resize(1366, 728)
    win.show()
    app = QtW.QApplication.instance()
    cut = []
    for name in win.pages.names:
        if name != 'Discover':
            win.open_page(name)
            for _ in range(5):
                app.processEvents()
            cut += [(name, b.text(), b.width(), b.minimumSizeHint().width()) for b in win.findChildren(QtW.QPushButton)
                    if b.isVisible() and b.width() < b.minimumSizeHint().width()]
    room = win.width()
    win.set_look(**look.DEFAULT)
    assert cut == [] and room == 1366
