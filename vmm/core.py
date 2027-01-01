# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Paths, the app data root, file helpers and the safety guards every write goes through."""
import ctypes, glob, hashlib, json, os, shutil, sys, tempfile, time

from . import APP_ID

IS_WIN = os.name == 'nt'
EXE = 'Vein-Win64-Test.exe'
WIN64 = ('Vein', 'Binaries', 'Win64')
UE4SS_MODS = WIN64 + ('ue4ss', 'Mods')
PAK_MODS = ('Vein', 'Content', 'Paks', '~mods')


# ---------------------------------------------------------------- data root
class DataRoot:
    """%LOCALAPPDATA%\\LovelessVein (or VMM_DATA / an explicit path in tests)."""
    SUBDIRS = ('library', 'ledger', 'backups', 'profiles', 'userdata', 'cache', 'logs', 'approvals', 'exports', 'savebackups')

    POINTER = 'data-root.txt'      # written next to the installed exe: which data folder that install uses

    def __init__(self, root=None):
        if not root:
            root = os.environ.get('VMM_DATA') or DataRoot.pointed() or os.path.join(
                os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), APP_ID)
        self.root = os.path.abspath(root)
        for s in self.SUBDIRS:
            os.makedirs(os.path.join(self.root, s), exist_ok=True)

    @staticmethod
    def pointed():
        """The data folder named in data-root.txt beside the running exe (frozen builds only)."""
        if not getattr(sys, 'frozen', False):
            return None
        try:
            with open(os.path.join(os.path.dirname(sys.executable), DataRoot.POINTER), encoding='utf-8') as fh:
                p = fh.read().strip()
            return p if p and os.path.isdir(p) else None
        except OSError:
            return None

    def __getattr__(self, name):
        if name in DataRoot.SUBDIRS:
            return os.path.join(self.root, name)
        raise AttributeError(name)

    def file(self, *parts):
        return os.path.join(self.root, *parts)

    def settings(self):
        return load_json(self.file('settings.json'), {})

    def save_settings(self, data):
        save_json(self.file('settings.json'), data)


# ---------------------------------------------------------------- helpers
def now_stamp():
    return time.strftime('%Y-%m-%d %H:%M:%S')


def file_stamp():
    return time.strftime('%Y%m%d-%H%M%S')


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def patient(fn, tries=40, wait=.025):
    """Windows refuses to open a file in the moment another thread replaces it, and to replace one that is being read: try for a second."""
    for n in range(tries):
        try:
            return fn()
        except PermissionError:
            if n == tries - 1:
                raise
            time.sleep(wait)


def load_json(path, default=None):
    def read():
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    try:
        return patient(read)
    except (OSError, ValueError):
        return default


class Damaged(ValueError):
    """A record file that is there but can't be read."""


def load_json_checked(path, default=None):
    """Like load_json for a record that must not be lost: a missing file gives default, one whose content is broken
    raises Damaged, so it is never taken for an empty one and saved over. A file that can't be opened right now (locked,
    no access) raises its OSError."""
    if not os.path.lexists(path):
        return default
    def read():
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    try:
        return patient(read)
    except ValueError as e:
        raise Damaged('%s: %s' % (path, e)) from e


def keep_damaged(path):
    """A copy of a damaged record beside it (once for the same bytes). -> the copy's path, or a few words if none could be made."""
    try:
        return _keep_damaged(path)
    except OSError as e:
        return '(no copy could be made: %s)' % e


def _keep_damaged(path):
    with open(path, 'rb') as fh:
        raw = fh.read()
    for old in sorted(glob.glob(glob.escape(path) + '.damaged-*')):
        try:
            with open(old, 'rb') as fh:
                if fh.read() == raw:
                    return old
        except OSError:
            pass
    kept = '%s.damaged-%s' % (path, time.strftime('%Y%m%d-%H%M%S'))
    shutil.copy2(path, kept)
    return kept


STATE = 'state.json'


def state_problem(data):
    """Why the manager's state file (safe mode, the switched-on mods, the game version seen last) can't be used, or None."""
    path = data.file(STATE)
    try:
        load_json_checked(path)
        return None
    except Damaged as e:
        return ('The manager\'s state file is damaged (%s). A copy was kept as %s. Until it is put back or removed, nothing '
                'that is recorded there is changed: safe mode, your switched-on mods, the game version seen last.'
                % (e, keep_damaged(path)))
    except OSError as e:
        return 'The manager\'s state file can\'t be read right now (%s). Nothing that is recorded there is changed.' % e


def load_state(data):
    """The state file, or {} if there is none or it can't be read (then save_state refuses)."""
    try:
        d = load_json_checked(data.file(STATE), {})
    except (Damaged, OSError):
        return {}
    return d if isinstance(d, dict) else {}


def save_state(data, st):
    """Never over a state file that is there but can't be read: it may hold safe mode. -> raises Damaged (a ValueError)."""
    why = state_problem(data)
    if why:
        raise Damaged(why)
    save_json(data.file(STATE), st)


def save_json(path, data, indent=1):
    if isinstance(data, dict) and 'schema' in data and 'mods' in data:
        raise ValueError('%s: a mod set is hand-laid text, change it with setedit.edit' % path)
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=indent, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())                                 # on disk before it replaces the old one
    patient(lambda: os.replace(tmp, path))


def atomic_write(path, data):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.vmm-', dir=os.path.dirname(path) or '.')
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_copy(src, dst):
    os.makedirs(os.path.dirname(dst) or '.', exist_ok=True)
    tmp = dst + '.vmm-tmp'
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def rel_key(rel):
    """Ledger key: forward slashes, case-folded (Windows paths are case-insensitive)."""
    return rel.replace('\\', '/').strip('/').lower()


class UnsafePath(ValueError):
    """A path that could lead out of the game folder (or the backups): '..', a drive, a ':' or an empty part."""


def unsafe_reason(rel):
    """Why this game-relative path is not allowed, or '' if it is fine. Slashes at either end are not judged here."""
    if not isinstance(rel, str):
        return 'not text'
    s = rel.replace('\\', '/').strip('/')
    if not s:
        return 'empty'
    if ':' in s:
        return 'a drive or ":" in it'
    if '\0' in s:
        return 'a NUL character in it'
    for part in s.split('/'):
        if not part:
            return 'an empty part ("//")'
        if not part.strip('. '):            # '..', '.', '...', '.. ': Windows drops trailing dots and spaces, so all of them mean a folder up or here
            return 'a part that is only dots and spaces (%r)' % part
    return ''


def norm_rel(rel):
    """A game-relative path with forward slashes and no slash at either end. Raises UnsafePath for one that could point anywhere
    but inside the game folder: every path the manager writes, deletes or backs up comes through here."""
    why = unsafe_reason(rel)
    if why:
        raise UnsafePath('%r is not a path inside the game folder: %s' % (rel, why))
    return rel.replace('\\', '/').strip('/')


def inside(root, path, real=False):
    """Is path the folder root or below it? real=True also follows links and junctions."""
    f = os.path.realpath if real else os.path.abspath
    r, p = os.path.normcase(f(root)), os.path.normcase(f(path))
    try:
        return os.path.commonpath([r, p]) == r
    except ValueError:                      # another drive
        return False


def game_path(game, rel):
    p = os.path.join(game, *norm_rel(rel).split('/'))
    if not inside(game, p):
        raise UnsafePath('%r leads out of the game folder' % rel)
    return p


def human_size(n):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return ('%d %s' % (n, unit)) if unit == 'B' else ('%.1f %s' % (n, unit))
        n /= 1024.0


# ---------------------------------------------------------------- game discovery
def find_game():
    try:
        from .engine import console_paths
        P = console_paths()
        return P.find_steam_game('1857950', ('Vein',)) or ''
    except Exception:
        return ''


def is_game_root(game):
    return bool(game) and os.path.isfile(os.path.join(game, *WIN64, EXE))


def save_root():
    return os.path.join(os.environ.get('LOCALAPPDATA') or '', 'Vein', 'Saved', 'SaveGames')


# ---------------------------------------------------------------- guards
class GuardError(Exception):
    pass


VORTEX_DIRS = (UE4SS_MODS, WIN64, PAK_MODS)


def vortex_staging():
    return os.path.join(os.environ.get('APPDATA') or '', 'Vortex', 'vein', 'mods')


def vortex_files(game, staging=None):
    """Signs that Vortex still has VEIN deployed: vortex.deployment*.json / .msgpack in the three folders it deploys
    into, or a deployment manifest in its VEIN staging folder (on this PC Vortex keeps them there as .msgpack; a purge
    deletes them). staging=False skips the staging check (tests)."""
    out = []
    for parts in VORTEX_DIRS:
        for pat in ('vortex.deployment*.json', 'vortex.deployment*.msgpack'):
            out += glob.glob(os.path.join(game, *parts, pat))
    st = vortex_staging() if staging is None else staging
    if st:
        out += glob.glob(os.path.join(st, 'vortex.deployment*.msgpack')) + glob.glob(os.path.join(st, 'vortex.deployment*.json'))
    return sorted(out)


def vortex_leftovers(game):
    """__folder_managed_by_vortex markers a purge leaves behind (harmless; the folders may hold mod logs/settings)."""
    out = []
    for d, _, files in os.walk(os.path.join(game, *UE4SS_MODS)):
        if '__folder_managed_by_vortex' in files:
            out.append(os.path.join(d, '__folder_managed_by_vortex'))
    return sorted(out)


def process_running(name):
    """True if a process with this image name runs (Windows Toolhelp; False elsewhere)."""
    if not IS_WIN:
        return False
    from ctypes import wintypes

    class PE32(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
                    ('th32DefaultHeapID', ctypes.c_void_p), ('th32ModuleID', wintypes.DWORD),
                    ('cntThreads', wintypes.DWORD), ('th32ParentProcessID', wintypes.DWORD),
                    ('pcPriClassBase', ctypes.c_long), ('dwFlags', wintypes.DWORD), ('szExeFile', ctypes.c_wchar * 260)]
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    if snap in (None, wintypes.HANDLE(-1).value):
        return False
    try:
        e = PE32()
        e.dwSize = ctypes.sizeof(PE32)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() == name.lower():
                return True
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return False


def check_writable_game(game, check_process=True, staging=None):
    """Raise GuardError if the manager must not write into this game folder now."""
    if not game or not os.path.isdir(game):
        raise GuardError('Game folder not found: %s' % game)
    v = vortex_files(game, staging)
    if v:
        raise GuardError('Vortex still has VEIN deployed (%d file(s), e.g. %s). Purge VEIN in Vortex first.'
                         % (len(v), v[0]))
    if check_process and process_running(EXE):
        raise GuardError('VEIN is running. Close the game first.')
