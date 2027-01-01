# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""The manager window (PySide6). Everything that changes the game goes through Session plans: the window shows the
plan, the user clicks Apply, and the plan's own hash is the approval. Long jobs run on a worker thread."""
import os, re, sys, threading, time, traceback

from PySide6.QtCore import QObject, QRunnable, QSize, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLineEdit,
                               QLabel, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

from . import APP_NAME, REPO, VERSION, STEAM_APPID
from .core import DataRoot, EXE, GuardError, WIN64, find_game, is_game_root, process_running, state_problem
from .deploy import DeployError, Ledger, recover, undo, verify
from .library import LibraryError
from .manifest import ManifestError
from .session import Session, SessionError
from . import checks, downloads, extras, icons, known, look, runreport, safemode, saves, sources, theme, veindb
from .gui_browse import BrowseTab
from .gui_downloads import DownloadsPage, SideCard
from .gui_extras import CodeDialog, ListDialog, ShareDialog
from .gui_home import HomePage
from .gui_mods import ModsPage, some
from .gui_nexus import NexusTab
from .gui_notices import Notices
from .gui_pages import AdvancedPage, HealthPage, HistoryPage, OptionsPage
from .gui_saves import SavesTab
from .gui_settings import SettingsTab
from .widgets import Banner, Pages, label, load_picture
try:
    from .gui_update import UpdateBar
except ImportError:                                           # a build without the updater
    UpdateBar = None

ERRORS = (DeployError, GuardError, LibraryError, ManifestError, SessionError, OSError, ValueError, KeyError)


# ------------------------------------------------------------------ worker
class _Sig(QObject):
    done = Signal(object)
    failed = Signal(str)


class Job(QRunnable):
    def __init__(self, fn, *a, **kw):
        super().__init__()
        self.fn, self.a, self.kw, self.sig = fn, a, kw, _Sig()

    def run(self):
        try:
            r = self.fn(*self.a, **self.kw)
        except ERRORS as e:
            self.sig.failed.emit(str(e))
            return
        except Exception:                                    # noqa: BLE001
            self.sig.failed.emit(traceback.format_exc(limit=6))
            return
        self.sig.done.emit(r)


class _Told(QObject):
    said = Signal(str)


class ErrorLog:
    """The built program has no console: an error in a button's function or a thread would vanish. This writes it to
    <data>\\logs\\errors.txt and says so: in the window once there is one, before that in a message box (from a thread,
    by way of a signal)."""
    def __init__(self, data):
        self.log, self.win, self.told = os.path.join(data.root, 'logs', 'errors.txt'), None, _Told()
        self.told.said.connect(self.show)
        sys.excepthook = lambda t, e, tb: self.note(''.join(traceback.format_exception(t, e, tb)))
        threading.excepthook = lambda a: self.note(''.join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))

    def note(self, text):
        try:
            os.makedirs(os.path.dirname(self.log), exist_ok=True)
            with open(self.log, 'a', encoding='utf-8') as fh:
                fh.write('--- %s  version %s\n%s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), VERSION, text))
        except OSError:
            pass
        last = text.strip().splitlines()[-1] if text.strip() else 'unknown error'
        self.told.said.emit('Something went wrong inside the manager: %s\n\nThe details are in %s.' % (last, self.log))

    def show(self, text):
        if self.win:
            self.win.tell(text, 'bad', actions=[('Show the file', lambda: self.win.show_file(self.log))], stay=True)
        else:
            QMessageBox.critical(None, APP_NAME, text)


def catch_errors(data, win=None):
    """-> the ErrorLog, with its hooks in place."""
    el = ErrorLog(data)
    el.win = win
    return el


# ------------------------------------------------------------------ dialogs
def plan_words(plan, modset=None):
    """What a plan does, in a few plain lines."""
    by = modset.by_id if modset else {}
    put, gone, back = ([o for o in plan.ops if o.kind == k] for k in ('put', 'delete', 'restore'))
    new = [o for o in put if not o.drift and not o.replaces_unmanaged]
    names = sorted({known.of(by[o.mod])['name'] if o.mod in by else o.mod for o in plan.ops if o.mod not in ('fix', 'retire')}, key=str.lower)
    lines = ['Mods this touches: ' + some(names, 8)] if names else []
    for n, text in ((len(put), 'added or updated'), (len(gone), 'removed'), (len(back), 'put back as before')):
        if n:
            lines.append('%d file%s %s' % (n, '' if n == 1 else 's', text))
    if len(new) < len(put):
        lines.append('%d of them replace files that are there now (copied to the backups first)' % (len(put) - len(new)))
    return lines


class PlanDialog(QDialog):
    """Shows exactly what a plan will do. Accepting it is the approval."""
    def __init__(self, parent, plan, title='Review changes', intro=''):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(min(900, theme.px(820)), min(700, theme.px(560)))
        v = QVBoxLayout(self)
        v.setSpacing(theme.px(8))
        v.addWidget(label('Nothing to change' if plan.empty else title, 'title'))
        if intro:
            v.addWidget(label(intro))
        ses = getattr(parent, 'session', None) or getattr(getattr(parent, 'win', None), 'session', None)
        for line in plan_words(plan, ses.modset if ses else None):
            v.addWidget(label(line))
        v.addWidget(label('Every file', 'head'))
        txt = QPlainTextEdit(plan.text(limit=400) + ''.join('\n  note: %s' % n for n in getattr(plan, 'notes', [])))
        txt.setReadOnly(True)
        txt.setAccessibleName('Every file this changes')
        txt.setFont(theme.mono())
        v.addWidget(txt, 1)
        v.addWidget(label('Replaced and removed files are backed up first. You can undo this whole change under History and undo.' if not plan.empty
                          else 'The game folder already matches your list.', 'sub'))
        bb = QDialogButtonBox()
        self.ok = bb.addButton('Apply', QDialogButtonBox.AcceptRole)
        self.ok.setObjectName('primary')
        bb.addButton('Cancel' if not plan.empty else 'Close', QDialogButtonBox.RejectRole)
        self.ok.setEnabled(not plan.empty and not any(o.drift for o in plan.ops if not plan.allow_drift))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)


# ------------------------------------------------------------------ main window
class MainWindow(QMainWindow):
    def __init__(self, data, game=None, set_path=None):
        super().__init__()
        self.data = data
        self.pool = QThreadPool.globalInstance()
        st = (data.settings() or {})
        self.game = game or st.get('game') or find_game()
        self.set_path = set_path
        self.session = None
        self.findings = []
        self.followers, self.covers = {}, {}
        self.paused_note = None                               # the notice about downloads that wait since last time
        self.was_running, self.checked, self.scan, self.last, self.quiet, self.ticket = False, False, None, None, {}, 0
        self.lock = threading.RLock()                         # held by whoever changes the library, the list or the game
        self.setWindowTitle('%s %s' % (APP_NAME, VERSION))
        self.look = look.load(data)
        theme.apply_theme(QApplication.instance(), self.look)
        self.resize(1360, 830)
        self.setMinimumSize(900, 560)
        self._build()
        self.restyle()
        QTimer.singleShot(50, self.startup)

    # ------------------------------------------------------------ layout
    def _build(self):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.side = QWidget()
        self.side.setObjectName('side')
        self.side.setAttribute(Qt.WA_StyledBackground)
        sv = QVBoxLayout(self.side)
        sv.setContentsMargins(10, 14, 10, 10)
        sv.setSpacing(4)
        self.brand = label('', wrap=False)
        self.brand.setTextFormat(Qt.RichText)
        self.brand.setAccessibleName(APP_NAME)
        self.logo = label('', wrap=False)
        bh = QHBoxLayout()
        bh.setSpacing(8)
        bh.addWidget(self.logo)
        bh.addWidget(self.brand, 1)
        sv.addLayout(bh)
        sv.addSpacing(8)
        self.side_area = QScrollArea()                        # big text in a low window: the menu scrolls
        self.side_area.setObjectName('menu')
        self.side_area.setFrameShape(QFrame.NoFrame)
        self.side_area.setWidgetResizable(True)
        self.side_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.side_area.setFocusPolicy(Qt.NoFocus)
        self.side_area.setAccessibleName('Pages')
        self.side_area.setWidget(self.side)
        self.side_card = SideCard(self)
        self.left = QWidget()
        self.left.setObjectName('side')
        self.left.setAttribute(Qt.WA_StyledBackground)
        lv = QVBoxLayout(self.left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(0)
        lv.addWidget(self.side_area, 1)
        lv.addWidget(self.side_card)
        h.addWidget(self.left)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        rv.addWidget(self._top())
        self.update_bar = UpdateBar(self) if UpdateBar else None
        if self.update_bar:
            rv.addWidget(self.update_bar)
        self.pages = Pages(sv)
        holder = QWidget()
        hv = QVBoxLayout(holder)
        hv.setContentsMargins(14, 10, 14, 8)
        hv.addWidget(self.pages)
        rv.addWidget(holder, 1)
        h.addWidget(right, 1)
        self.notices = Notices(self, holder)
        self.notices.changed = self.show_bell
        self.nexus = NexusTab(self)
        self.downloads = DownloadsPage(self)
        self.browse = BrowseTab(self)
        self.mods_page = ModsPage(self)
        self.health, self.history = HealthPage(self), HistoryPage(self)
        self.saves_page, self.tune = SavesTab(self), SettingsTab(self)
        self.advanced = AdvancedPage(self)
        self.options = OptionsPage(self)
        self.home = HomePage(self)
        self.pages.add(self.home, 'Home', 'home', 'Is everything ready?')
        self.pages.add(self.mods_page, 'My mods', 'mods', 'Switch your mods on and off')
        self.pages.add(self.browse, 'Discover', 'discover', 'Find VEIN mods')
        self.pages.add(self.downloads, 'Downloads', 'downloads', 'What is on its way, and what you got before')
        self.pages.add(self.nexus, 'Updates', 'updates', 'Newer versions of your mods')
        self.pages.add(self.health, 'Health', 'health', 'Problems and how to fix them')
        sv.addSpacing(12)
        self.pages.add(self.saves_page, 'Saves', 'saves', 'Look at your saves and back them up')
        self.pages.add(self.history, 'History and undo', 'history', 'Every change, and the way back')
        self.pages.add(self.tune, 'Mod settings', 'tune', 'Keys and values of your mods')
        sv.addStretch(1)
        self.pages.add(self.options, 'Options', 'options', 'Text size, contrast, game folder')
        self.pages.add(self.advanced, 'Advanced', 'advanced', 'Logs and tools')
        self.pages.currentChanged.connect(lambda _i: self.page_opened(self.pages.currentWidget()))
        # the names the rest of the window (and the tests) use
        self.tree, self.f_text, self.f_choice, self.f_fix = self.health.tree, self.health.text, self.health.choice, self.health.fix
        self.hist, self.log, self.lastrun = self.history.table, self.advanced.log, self.advanced.lastrun
        self.log_filter, self.log_ue4ss, self.log_vein = self.advanced.log_filter, self.advanced.log_ue4ss, self.advanced.log_vein
        self.setCentralWidget(w)
        for i in range(9):
            QShortcut(QKeySequence('Ctrl+%d' % (i + 1)), self, lambda i=i: self.pages.setCurrentWidget(self.pages.widget(i)))
        for keys, fn in (('Ctrl+F', self.focus_search), ('F5', self.refresh_all), ('Ctrl+Return', self.review_profile), ('Ctrl+=', lambda: self.bigger(1)),
                         ('Ctrl++', lambda: self.bigger(1)), ('Ctrl+-', lambda: self.bigger(-1)), ('Ctrl+0', lambda: self.set_look(size=100))):
            QShortcut(QKeySequence(keys), self, fn)
        self.setAcceptDrops(True)
        self.statusBar().showMessage('Ready')
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1500)

    def _top(self):
        self.top = top = QWidget()
        top.setObjectName('top')
        top.setAttribute(Qt.WA_StyledBackground)
        h = QHBoxLayout(top)
        h.setContentsMargins(14, 8, 14, 8)
        self.chip_game, self.chip_ue4ss, self.chip_state = (label('', 'chip', wrap=False) for _ in range(3))
        for c in (self.chip_game, self.chip_ue4ss, self.chip_state):
            c.setTextInteractionFlags(Qt.TextSelectableByMouse)
            h.addWidget(c)
        h.addStretch(1)
        self.profile_label = label('Profile', 'sub', wrap=False)
        h.addWidget(self.profile_label)
        self.profile_box = QComboBox()
        self.profile_box.setAccessibleName('Profile')
        self.profile_box.setToolTip('A saved list of mods. Picking one flips the switches; nothing changes in the game until you apply.')
        self.profile_box.activated.connect(self.tick_profile)
        h.addWidget(self.profile_box)
        self.btn_profile = QPushButton('Profiles')
        self.btn_profile.setToolTip('Save, rename, share or delete a list of mods')
        m = QMenu(self.btn_profile)
        m.addAction('Save the mods that are on as...', self.save_profile)
        self.act_rename = m.addAction('Rename this profile...', self.rename_profile)
        self.act_delete = m.addAction('Delete this profile...', self.delete_profile)
        m.addSeparator()
        m.addAction('Share my mods as a code...', self.share_list)
        m.addAction('Use a code...', lambda: CodeDialog(self).open())
        m.addAction('Check my mods on VeinDB (opens veindb.com)', self.check_on_veindb)
        m.aboutToShow.connect(self.profile_menu)
        self.btn_profile.setMenu(m)
        h.addWidget(self.btn_profile)
        self.btn_bell = QToolButton()
        self.btn_bell.clicked.connect(lambda *_: self.notices.open_list(self.btn_bell))
        h.addWidget(self.btn_bell)
        h.addSpacing(8)
        self.btn_play = QPushButton('PLAY')
        self.btn_play.setObjectName('play')
        self.btn_play.setToolTip('Starts VEIN through Steam')
        self.btn_play.clicked.connect(self.play)
        h.addWidget(self.btn_play)
        self.btn_more = QToolButton()
        self.btn_more.setText('\u25be')
        self.btn_more.setAccessibleName('More ways to play')
        self.btn_more.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(self.btn_more)
        self.act_safe = m.addAction('Play without mods', self.play_safe)
        self.act_safe.setToolTip('UE4SS, the ASI loader and mod paks are set aside for this launch and come back when the game closes.')
        m.setToolTipsVisible(True)
        m.addAction('Look at the game folder again (F5)', self.refresh_all)
        self.btn_more.setMenu(m)
        h.addWidget(self.btn_more)
        return top

    # ------------------------------------------------------------ look
    def set_look(self, **change):
        """New text size, theme, ...: saved, and used at once."""
        self.look = dict(self.look, **change)
        look.save(self.data, self.look)
        theme.apply_theme(QApplication.instance(), self.look)
        self.restyle()
        if self.session:
            self.refresh()
            self._show_findings(self.findings)

    def bigger(self, step):
        i = look.SIZES.index(self.look['size']) + step
        if 0 <= i < len(look.SIZES):
            self.set_look(size=look.SIZES[i])
            self.statusBar().showMessage('Text size: %d%%' % look.SIZES[i])

    def restyle(self):
        """What the style sheet cannot reach: icons, banners, fixed fonts, painted lists."""
        self.profile_box.setMinimumWidth(theme.px(140))
        self.profile_box.setMaximumWidth(theme.px(260))
        self.pages.restyle()
        self.side_width()
        self.brand.setText('<span style="color:%s">LOVELESS</span> VEIN' % theme.AMBER)
        self.brand.setFont(theme.head(13))
        self.logo.setPixmap(QPixmap(theme.resource('assets', 'logo.png')).scaledToHeight(theme.px(26), Qt.SmoothTransformation))
        self.btn_play.setIcon(icons.icon('play', theme.INK, theme.px(16)))
        self.btn_play.setIconSize(QSize(theme.px(16), theme.px(16)))
        self.btn_bell.setIconSize(QSize(theme.px(18), theme.px(18)))
        self.show_bell()
        self.notices.restyle()
        self.downloads.restyle()
        self.home.fill()
        for page in (self.home, self.downloads, self.mods_page, self.browse, self.nexus, self.health, self.saves_page, self.history, self.tune, self.options, self.advanced):
            page.banner.restyle()
        for box in (self.log, self.lastrun):
            box.setFont(theme.mono())
        self.fit_top()
        self.browse.regrid()
        self.options.show_look()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit_top()
        self.home.fill()
        for p in self.findChildren(Banner):
            p.restyle()

    def side_width(self):
        self.side.ensurePolished()
        self.left.setFixedWidth(self.side.minimumSizeHint().width() + theme.px(8))

    def show_bell(self):
        n = self.notices.unread
        self.btn_bell.setIcon(icons.icon('bell', theme.AMBER if n else theme.BONE, theme.px(18)))
        self.btn_bell.setText(str(n) if n else '')
        self.btn_bell.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if n else Qt.ToolButtonIconOnly)
        self.btn_bell.setAccessibleName('Notices, %d new' % n if n else 'Notices')
        self.btn_bell.setToolTip('What the manager told you')

    def fit_top(self):
        """Big text or a narrow window: the least needed parts of the top bar step aside, never the buttons."""
        parts = (self.chip_ue4ss, self.profile_label, self.chip_game)
        for w in parts:
            w.setVisible(not isinstance(w, QLabel) or bool(w.text()))
        self.profile_box.setMinimumWidth(theme.px(140))
        lay = self.top.layout()
        for w in parts + (None,):
            lay.invalidate()
            if lay.minimumSize().width() <= self.width() - self.left.width():
                return
            w.hide() if w else self.profile_box.setMinimumWidth(theme.px(90))

    def page_opened(self, w):
        self.side_area.ensureWidgetVisible(self.pages.buttons[self.pages.indexOf(w)])
        if w is self.browse:
            self.browse.opened()
        elif w is self.advanced and not self.lastrun.toPlainText():
            self.load_lastrun()

    def open_page(self, name):
        self.pages.open(name)

    def focus_search(self):
        page = self.pages.currentWidget()
        box = next((b for b in (getattr(page, 'search_box', None), getattr(page, 'search', None)) if isinstance(b, QLineEdit)), None)
        if box is None:
            self.open_page('My mods')
            box = self.mods_page.search
        box.setFocus()
        box.selectAll()

    def open_settings_of(self, mod_id):
        self.open_page('Mod settings')
        self.tune.open_mod(mod_id)

    def open_mod_page(self, nexus_id):
        self.open_page('Discover')
        self.browse.show_mod(nexus_id)

    def show_finding_for(self, f):
        self.open_page('Health')
        self.health.select(self.findings.index(f) if f in self.findings else 0)

    # ------------------------------------------------------------ helpers
    def tell(self, text, tone='info', actions=(), stay=False):
        """Something to know, in the corner of the window; it never stops the user. actions: [(words, function)]"""
        return self.notices.add(text, tone, actions, stay)

    def free(self):
        """No change is running and nothing is open that a refresh would pull away from under the user."""
        return self.isEnabled() and not QApplication.activeModalWidget() and not QApplication.activePopupWidget()

    def when_free(self, fn):
        if self.free():
            fn()
        else:
            QTimer.singleShot(300, lambda: self.when_free(fn))

    def locked(self, fn, *a, **kw):
        with self.lock:
            return fn(*a, **kw)

    def change(self, fn):
        """A short change to the library or the list from the window itself. A download being unpacked keeps it waiting only for a moment."""
        if not self.lock.acquire(timeout=.5):
            self.tell('The manager is still working on your files. Try again in a moment.', 'warn')
            return None
        try:
            return fn()
        finally:
            self.lock.release()

    def run_job(self, fn, done, *a, busy='Working...', **kw):
        """For changes to the game and what leads up to them: the window waits."""
        self.statusBar().showMessage(busy)
        self.setEnabled(False)
        j = Job(self.locked, fn, *a, **kw)

        def ok(r):
            self.setEnabled(True)
            self.statusBar().showMessage('Ready')
            done(r)

        def bad(msg):
            self.setEnabled(True)
            self.statusBar().showMessage('Failed')
            self.tell(msg, 'bad', stay=True)
        j.sig.done.connect(ok)
        j.sig.failed.connect(bad)
        self._job = j
        self.pool.start(j)

    def run_quiet(self, fn, done, busy='', failed=None, many=False, lock=False):
        """For everything else: the window stays usable. The same job is not started twice (busy is its name) unless many is set."""
        if busy in self.quiet.values() and not many:
            self.statusBar().showMessage('Already on it: ' + busy)
            return
        j = Job(self.locked, fn) if lock else Job(fn)
        self.quiet[j] = busy
        if busy:
            self.statusBar().showMessage(busy)

        def end():
            self.quiet.pop(j, None)
            if self.statusBar().currentMessage() == busy:
                self.statusBar().showMessage(next(iter(self.quiet.values()), '') or 'Ready')

        def ok(r):
            end()
            self.when_free(lambda: done(r))

        def bad(msg):
            end()
            (failed or (lambda m: self.tell(m, 'bad')))(msg)
        j.sig.done.connect(ok)
        j.sig.failed.connect(bad)
        self.pool.start(j)

    def show_file(self, path):
        """Opens the folder in Explorer with this file chosen."""
        import subprocess
        if os.path.isdir(path):
            os.startfile(path)
        elif os.path.exists(path):
            subprocess.Popen('explorer /select,"%s"' % os.path.normpath(path))

    def closeEvent(self, e):
        """Downloads stop here and can go on next time; a file that is being unpacked is finished first."""
        self.timer.stop()
        if self.update_bar:
            self.update_bar.go = False                        # its download stops here too and can go on next time
        self.nexus.queue.close()
        if self.lock.acquire(timeout=60):
            self.lock.release()
        super().closeEvent(e)

    def p(self, *rel):
        return os.path.join(self.game, *rel)

    # ------------------------------------------------------------ startup / refresh
    def startup(self):
        if not self.game or not is_game_root(self.game):
            if self.update_bar:
                self.update_bar.up()
            QMessageBox.information(self, APP_NAME, 'VEIN was not found. Choose the game folder (the one with Vein.exe).')
            self.choose_game()
            if not self.game:
                return
        sm = safemode.active(self.data)
        if sm and not process_running(EXE):
            try:
                safemode.exit(self.game, self.data)
                self.tell('Safe mode from last time was still on: your mods are back in place.', 'good')
            except GuardError as e:
                self.tell(str(e), 'warn', stay=True)
        r = recover(self.data, self.game)
        if r:
            self.tell('An interrupted change (%s) was rolled back.' % r, 'warn', stay=True)
        for why in (state_problem(self.data), Ledger(self.data, self.game).damaged):
            if why:
                self.tell(why, 'bad', stay=True)
        self.open_session()
        self.refresh()
        if self.update_bar:
            self.update_bar.up()                              # it runs: before the long checks, and before a link could open a question
        odd = checks.unknown_mods(self.game, self.session.ledger())
        if odd:
            self.tell('VEIN has %d mod(s) installed that this data folder knows nothing about (%s).\n\n'
                                'Data folder: %s\n\nIf you used the manager with another data folder, close this window and open it '
                                'with that one (--data). Applying changes from here could mix the two up.' % (
                                    len(odd), ', '.join(odd[:6]) + ('...' if len(odd) > 6 else ''), self.data.root), 'warn', stay=True)
        q = self.nexus.queue
        if q.fresh:                                           # first start of a version with a history: what the library knows
            for kw in downloads.from_library(self.session.lib.all()):
                q.record(**kw)
            q.save()
        self.downloads.refresh()
        rest = [i for i in q.active() if i['state'] == 'paused']
        if rest:
            self.paused_note = self.tell('%d download%s paused.' % (len(rest), ' is' if len(rest) == 1 else 's are'), 'info',
                      [('Go on', q.resume_all), ('Show', lambda: self.open_page('Downloads'))], stay=True)
        self.run_checks()
        self.load_lastrun()
        self.check_nxm_queue()
        if self.update_bar:
            self.update_bar.started()

    def open_session(self):
        self.change(self._open_session)

    def _open_session(self):
        try:
            self.session = Session(self.game, self.data, self.set_path)
        except ERRORS as e:
            self.tell('Could not load the mod set: %s' % e, 'bad', stay=True)
            self.session = Session(self.game, self.data, None)
        s = self.data.settings()
        s['game'] = self.game
        self.data.save_settings(s)

    def refresh(self):
        if not self.session:
            return
        self.covers = {k: pm for k, pm in self.covers.items() if pm is not None}      # a file may have arrived since
        led = self.session.ledger()
        sc_ver = ''
        try:
            log = open(self.p(*WIN64, 'ue4ss', 'UE4SS.log'), encoding='utf-8', errors='replace').read(400)
            m = re.search(r'UE4SS - v(\S+)', log)
            sc_ver = m.group(1) if m else ''
        except OSError:
            pass
        running = process_running(EXE)
        sm = safemode.active(self.data)
        fp = checks.fingerprint(self.game)
        ms = self.session.modset
        info = ms.build_info(fp['exe_stamp']) if ms else None
        self.chip_game.setText('VEIN ' + info['name'] if info else 'VEIN: a version this program does not know yet')
        self.chip_game.setToolTip('Build %s\nGame folder: %s\nData folder: %s\n%d files from %d mods in the game' % (
            fp['build'] or fp['exe_stamp'] or '?', self.game, self.data.root, len(led.files), len([m for m in led.mods() if m not in ('fix',)])))
        there = os.path.isfile(self.p(*WIN64, 'ue4ss', 'UE4SS.dll'))
        self.chip_ue4ss.setText('UE4SS ready' if there else 'No UE4SS')
        self.chip_ue4ss.setToolTip(('Version %s' % sc_ver if sc_ver else 'Not started yet') if there else 'Most mods need it. You can get it in Discover.')
        self.chip_state.setText('Playing without mods' if sm else 'VEIN is running')
        self.chip_state.setVisible(bool(running or sm))
        self.fit_top()
        self.btn_play.setEnabled(not running)
        self.btn_play.setText('PLAY' if not running else 'PLAYING')
        self.act_safe.setEnabled(not running)
        self.mods_page.fill()
        self.fill_profiles()
        self.history.fill()
        self.advanced.fill()
        self.nexus.fill()
        self.browse.refresh()
        self.downloads.refresh()
        self.home.fill()

    def refresh_all(self):
        self.refresh()
        self.run_checks()

    def fill_profiles(self):
        """The box names the profile that matches the switches, if one does."""
        names, on = self.session.profiles(), set(self.checked_ids())
        self.profile_box.clear()
        self.profile_box.addItems(['Not saved' if names else 'None saved'] + names)
        for n in names:
            try:
                if set(self.session.load_named_profile(n)) == on:
                    self.profile_box.setCurrentIndex(self.profile_box.findText(n))
                    break
            except (SessionError, KeyError, TypeError):
                continue

    def checked_ids(self):
        return self.mods_page.checked_ids()

    def cover_of(self, m):
        """The picture this mod ships of itself, or None."""
        k = m['id'], m['version']
        if k not in self.covers:
            p = self.session.lib.cover(m)
            pm = load_picture(p) if p else None
            self.covers[k] = pm if pm is not None and not pm.isNull() else None
        return self.covers[k]

    # ------------------------------------------------------------ mods
    def save_profile(self):
        if not self.session or not self.session.modset:
            return
        name, ok = QInputDialog.getText(self, 'Save profile', 'Name for the mods that are switched on now:')
        name = re.sub(r'[^\w .()+-]+', '', name).strip(' .')[:60] if ok else ''
        if name and (name not in self.session.profiles() or QMessageBox.question(
                self, APP_NAME, 'Replace the profile "%s"?' % name) == QMessageBox.Yes):
            ids = self.checked_ids()
            if not ids:
                self.tell('Switch on at least one mod first.', 'warn')
                return
            self.session.save_named_profile(name, ids)
            self.fill_profiles()
            self.statusBar().showMessage('Profile saved: %s' % name)

    def chosen_profile(self):
        return self.profile_box.currentText() if self.profile_box.currentIndex() > 0 else ''

    def profile_menu(self):
        name = self.chosen_profile()
        for a, words in ((self.act_rename, 'Rename "%s"...'), (self.act_delete, 'Delete "%s"...')):
            a.setEnabled(bool(name))
            a.setText(words % name if name else words.replace(' "%s"', ' this profile'))

    def rename_profile(self):
        old = self.chosen_profile()
        name, ok = QInputDialog.getText(self, 'Rename profile', 'New name:', QLineEdit.Normal, old)
        name = re.sub(r'[^\w .()+-]+', '', name).strip(' .')[:60] if ok else ''
        if not old or not name or name == old:
            return
        if name.lower() != old.lower() and name.lower() in [n.lower() for n in self.session.profiles()]:
            self.tell('There is already a profile "%s".' % name, 'warn')
            return
        self.session.rename_profile(old, name)
        self.fill_profiles()
        self.statusBar().showMessage('Profile renamed: %s' % name)

    def delete_profile(self):
        name = self.chosen_profile()
        if name and QMessageBox.question(self, APP_NAME, 'Delete the profile "%s"? Only the list goes; your mods stay as they are.' % name) == QMessageBox.Yes:
            self.session.delete_profile(name)
            self.fill_profiles()
            self.statusBar().showMessage('Profile deleted: %s' % name)

    def share_list(self):
        ids = self.checked_ids() if self.session else []
        if not ids:
            self.tell('Switch on at least one mod first.', 'warn')
            return
        name = self.chosen_profile() or 'My VEIN mods'
        ShareDialog(self, name, extras.share_code(self.session, name, ids), len(ids)).open()

    def check_on_veindb(self):
        ids = self.checked_ids() if self.session else []
        if ids:
            self.saves_page.send(veindb.mods_link(extras.share_code(self.session, self.chosen_profile() or 'My VEIN mods', ids)), 'your list of mods')
        else:
            self.tell('Switch on at least one mod first.', 'warn')

    def open_code(self, text):
        try:
            name, rows = extras.read_code(text)
        except extras.CodeError as e:
            self.tell(str(e), 'warn')
            return
        have, missing = extras.match(self.session, rows)
        ListDialog(self, name, rows, have, missing).open()

    def use_list(self, ids):
        """Switches exactly these mods on; nothing in the game changes until the user applies."""
        self.mods_page.set_checked(set(ids))
        self.open_page('My mods')

    def switch_on(self, ids):
        """Turns these on beside what is on already, with what they need."""
        self.open_page('My mods')
        self.mods_page.turn_on(ids)

    def tick_profile(self, i):
        if i < 1:
            return
        want = set(self.session.load_named_profile(self.profile_box.itemText(i)))
        self.mods_page.set_checked(want)
        gone = len(want - {m['id'] for m in self.mods_page.mods()})
        self.statusBar().showMessage('Profile chosen%s. Click "Review and apply" to use it.' % (
            ' (%d of its mods are no longer in the list)' % gone if gone else ''))

    def dragEnterEvent(self, e):
        if self._dropped(e):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = self._dropped(e)
        if paths and self.nexus and self.session and self.isEnabled():
            e.acceptProposedAction()
            QTimer.singleShot(0, lambda: self.nexus.add_paths(paths))

    @staticmethod
    def _dropped(e):
        return [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile() and u.toLocalFile().lower().endswith(('.zip', '.rar', '.7z'))]

    def review_profile(self):
        if not self.session or not self.session.modset or not self.isEnabled():
            return
        ids = self.checked_ids()
        nf = [i for i in ids if self.session.modset.by_id[i]['status'] == 'needs-fix']
        if nf and QMessageBox.question(self, APP_NAME, 'These mods are marked "Needs a fix": %s. Use them anyway?'
                                       % ', '.join(known.of(self.session.modset.by_id[i])['name'] for i in nf)) != QMessageBox.Yes:
            return
        self.run_job(self.session.plan_profile, lambda plan: self._confirm_apply(plan, ids), ids, busy='Working out the changes...')

    def _confirm_apply(self, plan, ids, fix=False, use=False, intro=''):
        code = sources.plan_code(self.session, plan)
        if code:
            by = self.session.modset.by_id if self.session.modset else {}
            name = lambda mid: known.of(by[mid])['name'] if mid in by else mid
            more = '\nand %d more' % (len(code) - 6) if len(code) > 6 else ''
            if QMessageBox.question(self, APP_NAME, 'This change puts program code into the game that you have not accepted '
                                    'before:\n%s\n\nIt runs inside the game with full access to your PC, and code made for '
                                    'another game build can crash VEIN. Use it anyway?\n\n"Yes" is remembered for exactly these '
                                    'files. If one of them changes, you are asked again.' % (
                                        '\n'.join('%s (%s, %s)' % (c['file'], name(c['mod']), c['state']) for c in code[:6]) + more)
                                    ) != QMessageBox.Yes:
                return
        d = PlanDialog(self, plan, intro=intro)
        if d.exec() != QDialog.Accepted:
            return
        for mid in sorted({c['mod'] for c in code}):
            sources.accept_code(self.data, name(mid), [c for c in code if c['mod'] == mid])
        def backup_first():
            # mods going away can take objects out of a save on its next load: copy the newest slot and autosave first
            if any(o.kind == 'delete' for o in plan.ops):
                try:
                    newest = saves.list_saves()
                    pick = [p for p in newest if not os.path.basename(p).lower().startswith('autosave_')][:1] + \
                           [p for p in newest if os.path.basename(p).lower().startswith('autosave_')][:1]
                    if pick:
                        saves.backup(self.data, pick, 'before-' + (plan.label or 'change')[:40])
                except OSError:
                    pass
        if use:
            fn = lambda: (backup_first(), self.session.apply_use(plan, plan.hash()))[1]
        elif fix:
            fn = lambda: (backup_first(), self.session.apply_fix(plan, plan.hash(), ids))[1]
        else:
            fn = lambda: (backup_first(), self.session.apply(plan, plan.hash(), ids=ids))[1]
        self.run_job(fn, lambda tid: (self.refresh(), self.run_checks(), self.tell('Done. The game matches your list now.', 'good', [
                         ('Play', self.start_game), ('Undo...', self.undo_newest)])),
                     busy='Applying...')

    # ------------------------------------------------------------ checks
    def run_checks(self):
        if not self.session:
            return
        self.ticket += 1
        mine = self.ticket

        def job():
            return checks.run_all(self.game, self.data, self.session.modset, self.session.ledger(), lib=self.session.lib)

        def done(r):
            if mine == self.ticket:                           # else the game has changed since: a newer check is on its way
                self.checked, self.scan = True, r[1]
                self._show_findings(r[0])
        self.run_quiet(job, done, busy='Checking...', many=True, lock=True)

    def _show_findings(self, F):
        self.findings = F
        self.health.fill(F)
        n = sum(1 for f in F if f.level in ('error', 'warn'))
        self.pages.note(self.health, str(n) if n else '')
        if self.session:
            self.mods_page.notices()
            self.mods_page.show_mod(self.mods_page.list.currentItem())
        self.home.fill()

    def fix_finding(self):
        cur = self.tree.currentItem()
        if cur is None or not self.findings[cur.data(0, Qt.UserRole)].fix:
            return
        f = self.findings[cur.data(0, Qt.UserRole)]
        choice = self.f_choice.currentIndex() if f.fix and f.fix['action'] == 'choose' else None
        self.run_job(self.session.plan_fix, lambda r: self._confirm_apply(r[0], r[1], fix=True), f.fix, choice, busy='Planning the fix...')

    # ------------------------------------------------------------ history
    def undo_newest(self):
        if QMessageBox.question(self, APP_NAME, 'Undo the newest change? Files come back from its backups, and your mod '
                                'selection and kept settings go back to how they were before it.') != QMessageBox.Yes:
            return
        def done(r):
            tid, skipped = r
            msg = 'Done. The game is back to how it was before that change (%s).' % tid
            if skipped:
                msg += '\n\nLeft alone because they changed since: \n' + '\n'.join(skipped[:20])
            self.tell(msg, 'warn' if skipped else 'good', stay=bool(skipped))
            self.mods_page.pending = {}
            self.refresh()
            self.run_checks()
        self.run_job(self.session.undo, done, busy='Undoing...')

    def verify(self):
        def done(v):
            odd = v['changed'] + v['missing']
            self.tell('Managed files: %d ok, %d changed, %d missing.%s' % (v['ok'], len(v['changed']), len(v['missing']), '\n\n' + '\n'.join(odd[:20]) if odd else ''),
                      'warn' if odd else 'good', [('Put them back...', self.review_profile)] if odd else [], stay=bool(odd))
        self.run_quiet(lambda: verify(self.data, self.game), done, busy='Comparing files...', lock=True)

    def uninstall_all(self):
        from .deploy import make_plan
        plan = make_plan(self.game, [], self.session.ledger(), label='uninstall all')
        d = PlanDialog(self, plan, 'Uninstall every managed mod', 'Every file the manager installed is removed and whatever was '
                       'there before is put back.')
        if d.exec() == QDialog.Accepted:
            self.run_job(lambda: self.session.apply(plan, plan.hash(), ids=[]), lambda _: self.refresh(), busy='Uninstalling...')

    # ------------------------------------------------------------ play
    def play(self):
        if self.mods_page.pending and QMessageBox.question(self, APP_NAME, 'You have changes waiting that are not in the game yet. Play without '
                                                           'them?') != QMessageBox.Yes:
            self.open_page('My mods')
            return
        self.start_game()

    def start_game(self):
        def go(_r=None):
            os.startfile('steam://run/%s' % STEAM_APPID)      # Steam starts it: no launch options touched
            self.statusBar().showMessage('Asked Steam to start VEIN')

        def no_copy(msg):
            self.tell('Your saves could not be copied before this start: ' + msg, 'warn')
            go()
        if self.data.settings().get('copy_saves', True):
            self.run_quiet(lambda: extras.copy_before_play(self.data), go, busy='Copying your newest save...', failed=no_copy)
        else:
            go()

    def play_safe(self):
        try:
            moved = safemode.enter(self.game, self.data)
        except ERRORS as e:
            self.tell(str(e), 'bad', stay=True)
            return
        self.tell('Safe mode: %s renamed aside. They come back when VEIN closes (or the next time the manager starts).' % (', '.join(moved) or 'nothing'))
        self.refresh()
        self.start_game()

    def tick(self):
        if not self.game:
            return
        running = process_running(EXE)
        if running != self.was_running:
            self.was_running = running
            if not running and safemode.active(self.data):
                try:
                    safemode.exit(self.game, self.data)
                    self.statusBar().showMessage('VEIN closed: safe mode ended, mods are back')
                except GuardError as e:
                    self.tell(str(e), 'warn', stay=True)
            if not running:
                QTimer.singleShot(1500, lambda: self.load_lastrun(tell=True))
            self.refresh()
        self.pump_logs()
        self.check_nxm_queue()
        if self.session:
            self.nexus.check_downloads()

    def pump_logs(self):
        from .engine import tail
        T = tail()
        want = {'ue4ss': self.log_ue4ss.isChecked(), 'vein': self.log_vein.isChecked()}
        paths = {'ue4ss': self.p(*WIN64, 'ue4ss', 'UE4SS.log'), 'vein': self.p('Vein', 'Saved', 'Logs', 'Vein.log')}
        flt = self.log_filter.text().strip().lower()
        for k, path in paths.items():
            if not want[k]:
                self.followers.pop(k, None)
                continue
            if k not in self.followers:
                self.followers[k] = T.FileFollower(path, from_start=False)
                try:
                    with open(path, 'rb') as fh:
                        fh.seek(max(0, os.path.getsize(path) - 20000))
                        tailtxt = fh.read().decode('utf-8', 'replace').splitlines()[1:]
                    for line in tailtxt[-200:]:
                        if not flt or flt in line.lower():
                            self.log.appendPlainText('[%s] %s' % (k, line))
                except OSError:
                    pass
            reset, lines = self.followers[k].read()
            if reset:
                self.log.appendPlainText('---- %s restarted ----' % os.path.basename(path))
            for line in lines:
                if not flt or flt in line.lower():
                    self.log.appendPlainText('[%s] %s' % (k, line))

    def load_lastrun(self, tell=False):
        """What the logs say about the last run. tell: VEIN has just closed, so say it in a sentence too."""
        def done(r):
            self.last = r
            self.lastrun.setPlainText('\n'.join(runreport.summary_lines(r)))
            self.home.fill()
            if tell:
                words, tone = extras.run_words(r)
                bad = tone in ('bad', 'warn')
                acts = [('See the report', self.show_report)] + ([('Play without mods', self.play_safe)] if bad else [])
                self.tell(words, tone, acts, stay=bad)
        self.run_quiet(lambda: runreport.last_run(self.game), done, busy='Reading the logs of the last run...',
                       failed=lambda msg: self.lastrun.setPlainText('Could not read the logs: %s' % msg))

    def show_report(self):
        self.open_page('Advanced')
        self.advanced.tabs.setCurrentIndex(0)

    # ------------------------------------------------------------ menu
    def choose_game(self):
        d = QFileDialog.getExistingDirectory(self, 'VEIN folder (contains Vein.exe)', self.game or 'C:\\')
        if d and is_game_root(d):
            self.game = d
            self.open_session()
            self.refresh()
        elif d:
            self.tell('That folder has no Vein\\Binaries\\Win64\\%s.' % EXE, 'warn')

    def choose_set(self):
        f, _ = QFileDialog.getOpenFileName(self, 'Mod set', os.path.dirname(self.set_path or ''), 'Mod sets (*.json)')
        if f:
            self.set_path = f
            self.open_session()
            self.refresh()

    def do_install(self):
        from . import install
        dest = install.default_dest()
        if QMessageBox.question(self, APP_NAME, 'Copy the program to %s and add Start-menu and desktop shortcuts and an Apps & '
                                'features entry (this user only, no admin)?' % dest) != QMessageBox.Yes:
            return
        self.run_job(lambda: install.install(self.data, dest, log=lambda *_: None),
                     lambda d: self.tell('Installed to %s.' % d, 'good'), busy='Installing...')

    def do_nxm(self):
        from . import install
        cur = install.reg_get(install.NXM_CMD) or '(none)'
        if QMessageBox.question(self, APP_NAME, 'Make this program the handler for nxm:// links? VEIN links come here; links '
                                'for every other game are passed on, unchanged, to the current handler:\n%s\n\nUninstalling '
                                'puts the current handler back.' % cur) != QMessageBox.Yes:
            return
        install.register_nxm_handler(self.data)
        self.tell('Done. "Mod Manager Download" on VEIN pages comes here now.', 'good')

    def check_nxm_queue(self):
        """'Mod Manager Download' links that Windows handed over (a look in our own folder; no network)."""
        if not self.nexus or not self.session or not self.free():
            return                                            # busy or a dialog is open: they wait in the folder
        from . import install
        links = install.take_links(self.data)
        if links:
            self.showNormal() if self.isMinimized() else None
            self.raise_()
            self.activateWindow()
            self.open_page('Downloads')
            for x in links:
                self.nexus.link(x)

    def show_licences(self):
        d = QDialog(self)
        d.setWindowTitle('Licenses')
        d.resize(760, 560)
        t = QPlainTextEdit()
        t.setReadOnly(True)
        for name in ('LICENSE.txt', 'THIRD-PARTY-NOTICES.txt'):
            p = theme.resource('release', name)
            t.appendPlainText(open(p, encoding='utf-8').read() + '\n' if os.path.isfile(p) else '%s is missing.\n' % name)
        t.moveCursor(t.textCursor().MoveOperation.Start)
        QVBoxLayout(d).addWidget(t)
        d.exec()

    def about(self):
        QMessageBox.information(self, APP_NAME, '%s %s\n\nBy Loveless Gaming. Made with AI assistance (Claude); artwork made with Google Gemini.\n\nFree software under the GNU GPL, version 3 or later, '
                                'without any warranty (see Licenses). Source code: %s\n\nNot made or endorsed by '
                                'the developers of VEIN or by Nexus Mods.' % (APP_NAME, VERSION, REPO))

    def export_help(self):
        self.run_quiet(lambda: runreport.export_help(self.game, self.data, self.findings),
                       lambda z: self.tell('Saved (names, ids and paths removed):\n%s' % z, 'good', [('Show the file', lambda: self.show_file(z))], stay=True),
                       busy='Exporting...', lock=True)


def default_set():
    """The released program holds only public.json: what is known about VEIN builds and mod files, and no mods."""
    return next((p for p in (theme.resource('manifests', n) for n in ('curated-2026-12-12.json', 'public.json')) if os.path.isfile(p)), None)


def run(data_root=None, game=None, set_path=None):
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    data = DataRoot(data_root)
    errors = catch_errors(data)                              # before the window: an error while it is built is kept too
    theme.apply_theme(app, look.load(data))
    st = load_state_set(data)
    from . import install
    mark = install.hold_window_mark(data)                    # noqa: F841  lives as long as the window
    try:
        w = MainWindow(data, game, set_path or st or default_set())
    except Exception:                                         # noqa: BLE001
        errors.note(traceback.format_exc())
        return 1
    errors.win = w
    w.show()
    return app.exec()


def load_state_set(data):
    from .core import load_json
    p = ((load_json(data.file('state.json'), {}) or {}).get('profile') or {}).get('set')
    return p if p and os.path.isfile(p) else None
