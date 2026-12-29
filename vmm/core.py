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


def save_json(path, data, indent=1):
    if isinstance(data, dict) and 'schema' in data and 'mods' in data:
        raise ValueError('%s: a mod set is hand-laid text, change it with setedit.edit' % path)
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=indent, ensure_ascii=False)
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


def norm_rel(rel):
    return rel.replace('\\', '/').strip('/')


def game_path(game, rel):
    return os.path.join(game, *norm_rel(rel).split('/'))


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
