# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Red-first GUI tests for the 2026-12-31 audits: errors outside jobs are logged and told (P1-D), and the real
background-job layer runs (P1-E)."""
import os, sys, threading
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
pytest.importorskip('PySide6.QtWidgets')
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication
from vmm import gui
from test_gui import batch, win  # noqa: F401  the window fixture


def pump(until, tries=200):
    import time
    for _ in range(tries):
        QApplication.processEvents()
        if until():
            return True
        time.sleep(.01)
    return False


def test_an_error_outside_a_job_is_logged_and_told(win, data):
    log = gui.catch_errors(data, win).log
    try:
        raise RuntimeError('a slot broke')
    except RuntimeError:
        sys.excepthook(*sys.exc_info())                        # what Qt does with an error in a button's function
    t = threading.Thread(target=lambda: 1 / 0)
    t.start()
    t.join()
    assert pump(lambda: sum(1 for m in win.msgs if m[0] == 'bad') >= 2)
    text = open(log, encoding='utf-8').read()
    assert 'RuntimeError: a slot broke' in text and 'ZeroDivisionError' in text
    assert any('a slot broke' in m[1] and 'errors.txt' in m[1] for m in win.msgs if m[0] == 'bad')


def test_the_real_job_layer_reports_a_failure_and_frees_the_window(win, monkeypatch):
    monkeypatch.undo()                                          # the fixture made jobs synchronous: put the real ones back
    from vmm import gui as g
    assert g.MainWindow.run_job.__name__ == 'run_job'
    seen, told = [], []
    monkeypatch.setattr(win, 'tell', lambda text, tone='info', actions=(), stay=False: told.append((tone, text)))

    def broken():
        raise ValueError('the disk said no')
    win.run_job(broken, seen.append, busy='Testing...')
    assert not win.isEnabled()
    QThreadPool.globalInstance().waitForDone(5000)
    win.pool.waitForDone(5000)
    assert pump(lambda: win.isEnabled())
    assert ('bad', 'the disk said no') in told and seen == []
    go = threading.Event()
    win.run_quiet(lambda: go.wait(5) and 42, seen.append, busy='Sum')
    win.run_quiet(lambda: 0, seen.append, busy='Sum')           # the same job is not started twice while it runs
    go.set()
    win.pool.waitForDone(5000)
    assert pump(lambda: seen == [42])
    pump(lambda: False, tries=20)
    assert seen == [42]
    win.run_quiet(broken, seen.append, busy='Bad')
    win.pool.waitForDone(5000)
    assert pump(lambda: ('bad', 'the disk said no') in told[1:])


def _dll_mod(tmp_path, win, data, game):
    """A mod with program code, added to the list and switched on (as after Add, then "Switch it on")."""
    import json
    from conftest import make_zip
    from vmm.session import Session
    arch = tmp_path / 'arch'
    make_zip(str(arch / 'lamp.zip'), {'Lamp.dll': b'MZ lamp code', 'Lamp.txt': 'read me'})
    p = tmp_path / 'set.json'
    d = json.loads(p.read_text())
    d['mods'].append({'id': 'lamp', 'name': 'Lamp', 'version': '1', 'status': 'install', 'batch': 1, 'archive': 'lamp.zip',
                      'map': {'Lamp.dll': 'Vein/Binaries/Win64/Lamp.dll'}, 'include': ['Lamp.dll']})
    p.write_text(json.dumps(d))
    win.session = Session(game, data, str(p))
    win.refresh()
    return os.path.join(game, 'Vein', 'Binaries', 'Win64', 'Lamp.dll')


def test_a_newly_added_mods_program_code_is_asked_about(tmp_path, win, data, game, monkeypatch):
    """0.7.1 audit P1-A: Add, switch on, Review and apply put a new .dll into the game without a question."""
    from PySide6.QtWidgets import QMessageBox
    from vmm import sources
    dll = _dll_mod(tmp_path, win, data, game)
    asked = []
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(lambda *a, **k: (asked.append(a[2]), QMessageBox.No)[1]))
    monkeypatch.setattr(win, 'checked_ids', lambda: ['homestead', 'lamp'])
    win.review_profile()
    assert any('program code' in q and 'Lamp.dll' in q for q in asked)
    assert not os.path.exists(dll) and sources.accepted(data) == {}
    asked.clear()
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(lambda *a, **k: (asked.append(a[2]), QMessageBox.Yes)[1]))
    win.review_profile()
    assert os.path.isfile(dll) and len(sources.accepted(data)) == 1
    asked.clear()
    win.review_profile()                                        # the same file is not asked about again
    assert not any('program code' in q for q in asked)


def test_run_keeps_an_error_while_the_window_is_built(data, monkeypatch):
    """The error log must be in place before MainWindow exists; a failure while it is built is kept and shown."""
    from PySide6.QtWidgets import QMessageBox
    shown = []
    monkeypatch.setattr(QMessageBox, 'critical', staticmethod(lambda *a, **k: shown.append(a[2])))
    monkeypatch.setattr(gui.theme, 'apply_theme', lambda *a, **k: None)
    from vmm import install
    monkeypatch.setattr(install, 'hold_window_mark', lambda d: None)

    class Broken:
        def __init__(self, *a, **k):
            raise RuntimeError('the window could not be built')
    monkeypatch.setattr(gui, 'MainWindow', Broken)
    assert gui.run(data_root=data.root) == 1
    log = os.path.join(data.root, 'logs', 'errors.txt')
    assert 'RuntimeError: the window could not be built' in open(log, encoding='utf-8').read()
    assert shown and 'errors.txt' in shown[0]


def test_run_hands_later_errors_to_the_window(data, monkeypatch):
    from vmm import install
    monkeypatch.setattr(gui.theme, 'apply_theme', lambda *a, **k: None)
    monkeypatch.setattr(install, 'hold_window_mark', lambda d: None)
    told = []

    class Fine:
        def __init__(self, *a, **k):
            pass

        def show(self):
            pass

        def tell(self, text, tone='info', actions=(), stay=False):
            told.append((tone, text))
    monkeypatch.setattr(gui, 'MainWindow', Fine)
    monkeypatch.setattr(QApplication, 'exec', lambda self: 0)
    assert gui.run(data_root=data.root) == 0
    try:
        raise KeyError('later')
    except KeyError:
        sys.excepthook(*sys.exc_info())
    assert told and told[0][0] == 'bad' and "KeyError: 'later'" in open(os.path.join(data.root, 'logs', 'errors.txt'), encoding='utf-8').read()


def test_a_damaged_ledger_or_state_file_is_told_and_nothing_changes(win, data, game, monkeypatch):
    """The window still opens with a damaged record, says why, and a change is refused before the game is touched."""
    from vmm.deploy import Ledger
    from test_deploy import snapshot
    led = Ledger(data, game)
    open(led.path, 'w', encoding='utf-8').write('{"files":')
    with open(data.file('state.json'), 'w', encoding='utf-8') as fh:
        fh.write('{"safe_mode": tr')
    raw = open(data.file('state.json'), 'rb').read()
    before = snapshot(game)
    monkeypatch.setattr(gui.MainWindow, 'run_job', lambda self, fn, done, *a, busy='', **kw: self._try(fn, done, *a, **kw))

    def _try(self, fn, done, *a, **kw):
        try:
            done(fn(*a, **kw))
        except gui.ERRORS as e:
            self.tell(str(e), 'bad', stay=True)
    monkeypatch.setattr(gui.MainWindow, '_try', _try, raising=False)
    win.startup()
    win.refresh()
    win.run_checks()
    bad = [m[1] for m in win.msgs if m[0] == 'bad']
    assert any('record of the files' in b and 'damaged' in b for b in bad)
    assert any('state file is damaged' in b for b in bad)
    win.msgs.clear()
    batch(win, 1)
    win.review_profile()
    assert any('damaged' in m[1] for m in win.msgs if m[0] == 'bad')
    assert snapshot(game) == before and open(data.file('state.json'), 'rb').read() == raw


def test_undo_in_the_window_over_a_damaged_state_file_is_told_and_changes_nothing(win, data, game, monkeypatch):
    """0.7.2 audit P1-A: History > Undo removed the mod files, then said the state file text ('nothing ... is changed')."""
    from test_deploy import snapshot
    batch(win, 1)
    win.review_profile()                                   # a real change to undo
    before = snapshot(game)
    with open(data.file('state.json'), 'w', encoding='utf-8') as fh:
        fh.write('{"safe_mode": tr')
    raw = open(data.file('state.json'), 'rb').read()

    def job(self, fn, done, *a, busy='', **kw):
        try:
            done(fn(*a, **kw))
        except gui.ERRORS as e:
            self.tell(str(e), 'bad', stay=True)
    monkeypatch.setattr(gui.MainWindow, 'run_job', job)
    win.msgs.clear()
    win.undo_newest()
    bad = [m[1] for m in win.msgs if m[0] == 'bad']
    assert any('state file is damaged' in b and 'Nothing was undone' in b for b in bad), win.msgs
    assert not [m for m in win.msgs if m[0] == 'good']
    assert snapshot(game) == before and open(data.file('state.json'), 'rb').read() == raw
