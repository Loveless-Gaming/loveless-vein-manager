# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""The strip for updates of the manager itself. Off: it is never seen and nothing is ever asked."""
import pytest
from test_gui import win                                      # noqa: F401  the window fixture
from vmm import gui_update, update

INFO = {'version': '9.1.0', 'file': 'LovelessVein-9.1.0.zip', 'size': 40 << 20, 'sha256': 'a' * 64, 'notes': ['Faster start']}


@pytest.fixture
def on(monkeypatch):
    calls = []
    monkeypatch.setattr(update, 'keys', lambda: ['ab' * 64])
    monkeypatch.setattr(update, 'check', lambda *a: calls.append('check') or dict(INFO))
    monkeypatch.setattr(update, 'is_ready', lambda t, i: False)
    monkeypatch.setattr(update, 'download', lambda data, info, progress: calls.append('download') or progress(20 << 20, 40 << 20))
    monkeypatch.setattr(gui_update, 'process_running', lambda n: False)
    return calls


def acts(bar):
    out = {}
    for i in range(bar.acts.count()):
        b = bar.acts.itemAt(i).widget()
        out[b.text()] = b
    return out


def texts(win):
    return [m[1] for m in win.msgs]


def test_off_means_off(win, monkeypatch):
    asked = []
    monkeypatch.setattr(update, '_open', lambda *a, **k: asked.append(a))
    monkeypatch.setattr(update, 'check', lambda *a: asked.append(a))
    monkeypatch.setattr(update, 'outcome', lambda *a: asked.append(a))
    win.startup()
    win.update_bar.look(True)
    win.options.show_look()
    assert not asked and win.update_bar.isHidden() and win.update_bar.state == '' and win.options.auto is None
    assert 'self_update' not in win.data.settings()


def test_asks_once_and_looks_only_after_yes(win, on):
    bar = win.update_bar
    bar.started()
    assert bar.state == 'ask' and not on and set(acts(bar)) == {'Yes, look for me', 'No, I will look myself'}
    bar.news = None
    bar.show_state('')
    bar.started()                                             # not answered: that is a no, and it does not ask again
    assert bar.state == '' and not on
    bar.set_auto(True)
    bar.started()
    assert on == ['check'] and bar.state == 'found' and 'Faster start' in bar.words.text() and '40 MB' in bar.words.text()
    bar.show_state('')
    bar.started()
    assert on == ['check']                                    # once a day
    bar.look(True)
    assert on == ['check'] * 2                                # a click always asks


def test_yes_no_and_nothing_new(win, on, monkeypatch):
    bar = win.update_bar
    bar.started()
    acts(bar)['No, I will look myself'].click()
    assert bar.state == '' and not on and bar.setting()['auto'] is False
    bar.show_state('ask', 'x', [('Yes', bar.yes)])
    acts(bar)['Yes'].click()
    assert on == ['check'] and bar.state == 'found'
    bar.show_state('')
    monkeypatch.setattr(update, 'check', lambda: None)
    bar.look()
    assert not any('newest version' in t for t in texts(win))
    bar.look(True)
    assert any('newest version' in t for t in texts(win))


def test_get_it_pause_and_restart(win, on, monkeypatch):
    bar = win.update_bar
    bar.found(dict(INFO))
    acts(bar)['Get it'].click()
    assert on == ['download'] and bar.state == 'ready' and 'Restart and update' in acts(bar)
    monkeypatch.setattr(win, 'run_quiet', lambda fn, done, busy='', failed=None, **k: on.append((fn, done, failed)))
    bar.load()
    fn, done, failed = on.pop()
    bar.moved('Getting: ', (10 << 20, 40 << 20))
    assert bar.words.text() == 'Getting: 10 of 40 MB' and bar.bar.value() == 250
    acts(bar)['Pause'].click()
    assert bar.state == 'paused' and bar.go is False
    failed('Download stopped.')
    assert bar.state == 'paused'                              # that was the pause, not a failure
    acts(bar)['Go on'].click()
    failed2 = on.pop()[2]
    failed2('GitHub answered 503')
    assert bar.state == 'failed' and 'Try again' in acts(bar) and '503' in bar.words.text()


def test_cancel_throws_the_download_away(win, on, monkeypatch):
    bar, gone = win.update_bar, []
    monkeypatch.setattr(update, 'forget', lambda data, info=None: gone.append(1))
    bar.found(dict(INFO))
    bar.cancel()
    assert bar.state == '' and gone == [1]


def test_restart_waits_for_vein_and_asks_about_changes(win, on, monkeypatch):
    bar, began = win.update_bar, []
    monkeypatch.setattr(gui_update.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(update, 'begin', lambda *a: began.append(a))
    monkeypatch.setattr(win, 'close', lambda: began.append('closed'))
    bar.info = dict(INFO)
    monkeypatch.setattr(gui_update, 'process_running', lambda n: True)
    bar.restart()
    assert not began and any('Close VEIN first' in t for t in texts(win))
    monkeypatch.setattr(gui_update, 'process_running', lambda n: False)
    win.mods_page.pending = {'x': True}
    monkeypatch.setattr(gui_update.QMessageBox, 'question', staticmethod(lambda *a, **k: gui_update.QMessageBox.No))
    bar.restart()
    assert not began
    win.mods_page.pending = {}
    bar.restart()
    assert began[1] == 'closed' and began[0][3][-2:] == ['--data', win.data.root]
    monkeypatch.undo()


@pytest.mark.parametrize('res,word', [('done', 'updated from'), ('back', 'is back'), ('kept', 'was not put in')])
def test_news_after_the_restart(win, on, monkeypatch, res, word):
    monkeypatch.setattr(update, 'outcome', lambda *a: {'result': res, 'from': '0.6.0', 'to': '9.1.0', 'why': 'in use'})
    for f in ('clean', 'tidy', 'forget'):
        monkeypatch.setattr(update, f, lambda *a, f=f: on.append(f))
    win.update_bar.keep(auto=True)
    win.update_bar.started()
    assert any(word in t for t in texts(win))
    assert ('clean' in on) == (res == 'done') and ('tidy' in on) == (res == 'back')
    if res == 'back':
        assert win.update_bar.state == ''                     # the version that failed is not offered again by itself
        win.update_bar.look(True)
        assert win.update_bar.state == 'found'


def test_a_version_that_does_not_run_is_not_offered_again(win, on, monkeypatch):
    bar = win.update_bar
    def begin(*a):
        raise update.DoesNotRun('no')
    monkeypatch.setattr(update, 'begin', begin)
    for f in ('tidy', 'forget'):
        monkeypatch.setattr(update, f, lambda *a, f=f: on.append(f))
    bar.info = dict(INFO)
    with pytest.raises(update.DoesNotRun):
        bar.begin([])
    assert bar.state == '' and on == ['tidy', 'forget'] and bar.setting()['bad'] == '9.1.0'


def test_the_new_version_reports_before_anything_can_wait(win, on, monkeypatch):
    order = []
    monkeypatch.setattr(update, 'outcome', lambda *a: order.append('up'))
    for name in ('open_session', 'refresh', 'run_checks', 'check_nxm_queue'):
        monkeypatch.setattr(win, name, lambda name=name: order.append(name))
    win.startup()
    assert order[:3] == ['open_session', 'refresh', 'up'] and order.count('up') == 1 and 'check_nxm_queue' in order[3:]


def test_closing_the_window_stops_the_download(win, on):
    win.update_bar.go = True
    win.close()
    assert win.update_bar.go is False


def test_options_has_the_switch_only_when_on(win, on):
    from vmm.gui_pages import OptionsPage
    p = OptionsPage(win)
    assert p.auto is not None
    win.options = p
    p.auto.click()
    assert win.update_bar.setting()['auto'] is True
