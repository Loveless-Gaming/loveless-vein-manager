# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""The strip under the top bar for newer versions of the manager itself: it asks once whether it may look, and shows an update from "it is out"
to "restart". Hidden unless there is something to say. All the work is in update.py; without a trusted key nothing here ever goes online."""
import sys, time

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QFrame, QMessageBox, QProgressBar, QVBoxLayout

from . import APP_NAME, VERSION, update
from .core import EXE, process_running
from .install import program_dir
from .widgets import Flow, button, clear, label

GETTING, LOOKING = 'Getting the update...', 'Looking for a newer version of the manager...'
DAY = 20 * 3600                                               # "once a day" for someone who plays at about the same time
ASK = ('May the manager look for newer versions of itself?\nAt most once a day, when you start it, it asks GitHub for one small file. It sends only its own version number, '
       'nothing about you or your mods; like any website, GitHub sees your internet address. You can change this in Options.')


class _Sig(QObject):
    moved = Signal(object, object)


class UpdateBar(QFrame):
    """state: '' | ask | found | loading | paused | failed | ready | restart"""
    def __init__(self, win):
        super().__init__()
        self.win, self.info, self.state, self.go, self.drop, self.news = win, None, '', True, False, None
        self.setObjectName('notice')
        self.setProperty('tone', 'info')
        self.setAttribute(Qt.WA_StyledBackground)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 8, 14, 10)
        v.setSpacing(6)
        self.words = label('')
        self.words.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName('Download of the update')
        self.acts = Flow()
        v.addWidget(self.words)
        v.addWidget(self.bar)
        v.addLayout(self.acts)
        self.sig = _Sig()
        self.sig.moved.connect(self.moved)
        self.hide()

    # ------------------------------------------------------------ settings
    @staticmethod
    def on():
        return bool(update.keys())

    def setting(self):
        s = self.win.data.settings().get('self_update')
        return s if isinstance(s, dict) else {}

    def keep(self, **kw):
        st = self.win.data.settings()
        st['self_update'] = dict(self.setting(), **kw)
        self.win.data.save_settings(st)

    def set_auto(self, on):
        self.keep(auto=bool(on))
        self.win.options.show_look()
        if self.state == 'ask':
            self.show_state('')

    def yes(self):
        self.set_auto(True)
        self.look()

    # ------------------------------------------------------------ what it shows
    def show_state(self, state, text='', actions=()):
        here = self.isAncestorOf(self.win.focusWidget()) if self.win.focusWidget() else False
        self.state = state
        self.setVisible(bool(state))
        self.words.setText(text)
        self.setAccessibleName(text)
        self.bar.setVisible(state in ('loading', 'paused'))
        clear(self.acts)
        for n, (words, fn) in enumerate(actions):
            b = button(words, fn, n == 0)
            self.acts.addWidget(b)
            if here and n == 0:                               # the keyboard stays where it was
                b.setFocus()

    # ------------------------------------------------------------ start of the window
    def up(self):
        """This version runs: the helper that waits after an update may go. Before anything that could keep the window waiting."""
        if update.keys() and self.news is None:
            self.news = update.outcome(self.win.data, program_dir()) or {}

    def started(self):
        """After the window has opened: news about an update that just happened, else the daily look or the one question."""
        if not update.keys():
            return
        self.up()
        o = self.news
        if o and o['result'] in ('done', 'clean'):
            if o['result'] == 'done':
                self.win.tell('The manager was updated from %s to %s.' % (o['from'], o['to']), 'good', stay=True)
            self.win.run_quiet(lambda: update.clean(self.win.data, program_dir()), lambda _r: None, failed=lambda _m: None, busy='Tidying up after the update...')
            return
        if o and o['result'] == 'back':
            self.give_up(o['to'])
            self.win.tell('Version %s of the manager did not start on this PC, so %s is back. Nothing was lost.' % (o['to'], o['from']), 'warn', stay=True)
        elif o:
            self.win.tell('The update to %s was not put in: %s. You still have %s.' % (o['to'], o['why'], VERSION), 'warn', stay=True)
        s = self.setting()
        if 'auto' not in s:
            self.keep(auto=False)                             # asked once: closing the window without an answer means no
            self.show_state('ask', ASK, [('Yes, look for me', self.yes), ('No, I will look myself', lambda: self.set_auto(False))])
        elif s['auto'] and not 0 <= time.time() - s.get('looked', 0) < DAY:
            self.look()

    def give_up(self, version):
        self.keep(bad=version)
        self.win.run_quiet(lambda: (update.tidy(program_dir(), 15), update.forget(self.win.data)), lambda _r: None, failed=lambda _m: None, busy='Tidying up...')

    def look(self, asked=False):
        """asked: the user clicked "Check for updates", so also say when there is nothing or it did not work."""
        if not update.keys() or self.state in ('loading', 'restart'):
            return

        def done(info):
            self.keep(looked=int(time.time()))
            if info and (asked or info['version'] != self.setting().get('bad')):
                self.found(info)
            elif asked:
                self.win.tell('You have the newest version (%s).' % VERSION, 'good')
        self.win.run_quiet(update.check, done, busy=LOOKING,
                           failed=lambda m: self.win.tell(m, 'warn') if asked else None)

    def found(self, info):
        self.info = info
        have = update.part_size(self.win.data, info)
        self.show_state('found', 'Version %s of the manager is out (you have %s). %.0f MB.%s' % (
            info['version'], VERSION, info['size'] / 1048576, ''.join('\n\u2022 ' + n for n in info['notes'])),
            [('Go on with the download' if have else 'Get it', self.load), ('Not now', lambda: self.show_state(''))])

    # ------------------------------------------------------------ download
    def load(self):
        if GETTING in self.win.quiet.values():                # the one that was paused needs a moment to let go
            self.win.statusBar().showMessage('One moment, then click again.')
            return
        info, data, target = self.info, self.win.data, program_dir()
        self.go, self.drop = True, False
        self.show_state('loading', 'Getting version %s...' % info['version'], [('Pause', self.pause), ('Cancel', self.cancel)])
        self.bar.setRange(0, 1000)
        self.bar.setValue(update.part_size(data, info) * 1000 // info['size'])
        last = [0]

        def step(kind):
            def progress(done, whole):
                if time.monotonic() - last[0] > .2:
                    last[0] = time.monotonic()
                    self.sig.moved.emit(kind, (done, whole))
                return self.go
            return progress

        def job():
            if not update.is_ready(target, info):
                update.download(data, info, step('Getting version %s: ' % info['version']))
                if getattr(sys, 'frozen', False):
                    update.prepare(data, info, target, step('Unpacking version %s: ' % info['version']))
        self.win.run_quiet(job, lambda _r: self.ready(), busy=GETTING, failed=self.stopped)

    def moved(self, kind, n):
        if kind == 'failed':                                  # the restart came to nothing; the reason stands in a notice
            self.show_state('')
            if n:                                             # that version does not run here: do not offer it by itself again
                self.give_up(self.info['version'])
        elif self.state == 'loading':
            self.words.setText('%s%.0f of %.0f MB' % (kind, n[0] / 1048576, n[1] / 1048576))
            self.bar.setValue(n[0] * 1000 // max(1, n[1]))

    def pause(self):
        self.go = False
        self.show_state('paused', 'Version %s: paused.' % self.info['version'], [('Go on', self.load), ('Cancel', self.cancel)])

    def cancel(self):
        self.go, self.drop = False, True
        self.show_state('')
        if GETTING not in self.win.quiet.values():
            update.forget(self.win.data)

    def stopped(self, why):
        if self.drop:
            update.forget(self.win.data)
        if self.state == 'loading':
            self.show_state('failed', why, [('Try again', self.load), ('Close', lambda: self.show_state(''))])

    def ready(self):
        if self.state == 'loading':
            self.show_state('ready', 'Version %s is ready. The manager closes and opens again by itself; your mods and settings stay as they are.' % self.info['version'],
                            [('Restart and update', self.restart), ('Later', lambda: self.show_state(''))])

    # ------------------------------------------------------------ restart
    def restart(self):
        win = self.win
        if process_running(EXE):
            win.tell('Close VEIN first, then click "Restart and update" again.', 'warn')
            return
        if any(b != LOOKING for b in win.quiet.values()):
            win.tell('The manager is still busy with something else. Try again in a moment.', 'warn')
            return
        n = len(win.mods_page.pending)
        if n and QMessageBox.question(win, APP_NAME, '%d change%s not applied yet and will be forgotten.\n\nRestart anyway?' % (
                n, ' is' if n == 1 else 's are')) != QMessageBox.Yes:
            return
        if not getattr(sys, 'frozen', False):
            win.tell('Running from source: nothing is swapped.')
            return
        args = list(sys.argv[1:])
        if '--data' not in args:
            args += ['--data', win.data.root]
        self.show_state('restart', 'Starting version %s. This window closes in a moment...' % self.info['version'])
        win.run_job(self.begin, lambda _p: win.close(), args, busy='Starting the new version...')

    def begin(self, args):
        try:
            return update.begin(self.win.data, self.info, program_dir(), args)
        except Exception as e:
            self.sig.moved.emit('failed', isinstance(e, update.DoesNotRun))
            raise
