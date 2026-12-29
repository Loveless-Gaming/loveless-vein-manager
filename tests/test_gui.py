# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen GUI test of the write paths: select batch -> apply, Fix -> apply, Settings save (managed + game config),
Undo. Dialogs auto-accept; jobs run synchronously."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from conftest import write
from test_session import setup_set, MODS

QtW = pytest.importorskip('PySide6.QtWidgets')
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from vmm import gui, gui_settings


@pytest.fixture
def win(tmp_path, game, data, monkeypatch):
    app = QApplication.instance() or QApplication([])
    msgs = []
    monkeypatch.setattr(QMessageBox, 'information', staticmethod(lambda *a, **k: msgs.append(('info', a[2]))))
    monkeypatch.setattr(QMessageBox, 'warning', staticmethod(lambda *a, **k: msgs.append(('warn', a[2]))))
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(gui.PlanDialog, 'exec', lambda self: QDialog.Accepted)
    monkeypatch.setattr(gui_settings.DiffDialog, 'exec', lambda self: QDialog.Accepted)
    monkeypatch.setattr(gui.MainWindow, 'run_job', lambda self, fn, done, *a, busy='', **kw: done(fn(*a, **kw)))
    monkeypatch.setattr(gui.MainWindow, 'run_quiet', lambda self, fn, done, busy='', failed=None, many=False, lock=False: done(fn()))
    real = gui.MainWindow.tell

    def tell(self, text, tone='info', actions=(), stay=False):
        msgs.append((tone, text, {words: fn for words, fn in actions}))
        real(self, text, tone, actions, stay)
    monkeypatch.setattr(gui.MainWindow, 'tell', tell)
    monkeypatch.setattr(gui.os, 'startfile', lambda p: msgs.append(('start', p, {})), raising=False)
    monkeypatch.setattr(gui.QTimer, 'singleShot', staticmethod(lambda *a, **k: None))   # no auto-startup
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'lad'))                             # no real saves
    write(os.path.join(game, 'Vein', 'Saved', 'Config', 'Windows', 'GameUserSettings.ini'),
          '[/Script/Engine.GameUserSettings]\nFrameRateLimit=0.000000\n')
    w = gui.MainWindow(data, game, setup_set(tmp_path))
    w.timer.stop()
    w.nexus.queue.spawn = lambda fn: fn()                     # downloads run on the spot
    w.open_session()
    w.refresh()
    w.msgs = msgs
    yield w
    w.close()
    w.deleteLater()                                           # a window that lives on is restyled with every new one, and all get slow
    app.sendPostedEvents(None, QEvent.DeferredDelete)


def batch(win, n):
    win.advanced.batch_spin.setValue(n)
    win.advanced.select_batch()


def _set_text(table, key, value):
    for i in range(table.rowCount()):
        if table.item(i, 0).text() == key:
            table.item(i, 1).setText(value)
            return
    raise KeyError(key)


def test_gui_write_paths(win, game, data):
    from vmm.session import Session
    cfg = os.path.join(game, *(MODS + 'Homestead/Scripts/config.lua').split('/'))
    # select batch 1 and apply
    batch(win, 1)
    assert win.checked_ids() == ['homestead']
    win.review_profile()
    assert os.path.isfile(cfg) and win.hist.rowCount() == 1
    # settings: managed file -> overlay
    st = win.pages.page('Mod settings')
    st.reload()
    sf = next(f for f in st.files if f.label == 'Homestead: Scripts/config.lua')
    st.load(sf)
    _set_text(st.table, 'QUICKSTACK_KEY', 'F10')
    st.save()
    assert '"F10"' in open(cfg).read() and win.session.overlays()
    # settings: game config -> extedit
    sf2 = next(f for f in st.files if f.label == 'GameUserSettings.ini')
    st.load(sf2)
    _set_text(st.table, '/Script/Engine.GameUserSettings.FrameRateLimit', '120.000000')
    st.save()
    assert 'FrameRateLimit=120.000000' in open(sf2.path).read()
    st.undo_external()
    assert 'FrameRateLimit=0.000000' in open(sf2.path).read()
    # undo the overlay fix from History
    win.undo_newest()
    assert '"F7"' in open(cfg).read() and Session(game, data).overlays() == {}
    assert not [m for m in win.msgs if m[0] == 'warn'], win.msgs


def test_gui_fix_from_checks(win, game, data):
    write(os.path.join(game, *(MODS + 'Old/__folder_managed_by_vortex').split('/')), '')
    write(os.path.join(game, *(MODS + 'Old/Old.log').split('/')), 'x')
    win.run_checks()
    idx = next(i for i, f in enumerate(win.findings) if f.id == 'leftover')
    item = next(win.tree.topLevelItem(i) for i in range(win.tree.topLevelItemCount())
                if win.tree.topLevelItem(i).data(0, gui.Qt.UserRole) == idx)
    win.tree.setCurrentItem(item)
    win.fix_finding()
    assert not os.path.exists(os.path.join(game, *(MODS + 'Old').split('/')))
    win.undo_newest()
    assert os.path.isfile(os.path.join(game, *(MODS + 'Old/Old.log').split('/')))


def test_gui_refuses_writes_while_vein_runs(win, game, data, vein):
    from vmm.core import GuardError
    cfg = os.path.join(game, *(MODS + 'Homestead/Scripts/config.lua').split('/'))
    batch(win, 1)
    vein.running = True
    with pytest.raises(GuardError):                    # run_job is synchronous here, so the guard's error comes straight out
        win.review_profile()
    assert not os.path.exists(cfg)
    vein.running = False
    win.review_profile()
    assert os.path.isfile(cfg)


def test_warns_when_the_data_folder_does_not_know_the_installed_mods(win, game, data, tmp_path):
    batch(win, 1)
    win.review_profile()
    win.startup()
    assert not [m for m in win.msgs if 'knows nothing about' in m[1]]             # the right folder: no fuss
    other = gui.MainWindow(gui.DataRoot(str(tmp_path / 'other-data')), game, win.set_path)
    other.timer.stop()
    other.startup()
    warn = [m[1] for m in win.msgs if 'knows nothing about' in m[1]]
    assert len(warn) == 1 and 'Homestead' in warn[0] and 'other-data' in warn[0]
    other.close()
