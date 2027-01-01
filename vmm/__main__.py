# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""LovelessVein.exe / python -m vmm: no arguments (or --data/--game/--set only) opens the window; a command runs the CLI;
--install / --uninstall / --nxm / --register-nxm / --unregister-nxm are the installer and link handler."""
import sys

CLI_COMMANDS = {'status', 'plan', 'deploy', 'import', 'undo', 'verify', 'ledger', 'uninstall-all', 'check', 'fix', 'lastrun',
                'export', 'updates'}
SETUP_FLAGS = {'--finish-update', '--install', '--uninstall', '--nxm', '--register-nxm', '--unregister-nxm'}


def _opts(argv):
    opts, it = {}, iter(argv)
    for a in it:
        if a in ('--data', '--game', '--set', '--dest', '--nxm', '--pid'):
            opts[a[2:]] = next(it, None)
        elif a.startswith('--'):
            opts[a[2:]] = True
    return opts


def _message(text, error=False):
    """Setup runs without a console window: show the outcome in a message box."""
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, 'Loveless VEIN Manager', 0x10 if error else 0x40)
    except Exception:                                         # noqa: BLE001
        print(text)


def setup(argv):
    from .core import DataRoot
    from . import install
    o = _opts(argv)
    data = DataRoot(o.get('data'))
    try:
        if o.get('nxm'):
            install.handle_nxm(data, o['nxm'])
            return 0
        if o.get('finish-update'):
            from . import update
            update.helper(data, int(o['pid']))
            return 0
        if o.get('install'):
            dest = install.install(data, o.get('dest'), desktop=not o.get('no-desktop'), register_nxm=bool(o.get('with-nxm')),
                                   log=lambda *_: None)
            if not o.get('quiet'):
                _message('Installed to %s.\n\nStart it from the Start menu or the desktop shortcut.' % dest)
            return 0
        if o.get('uninstall'):
            from .core import find_game
            leftover = install.uninstall(data, remove_mods=bool(o.get('remove-mods')), game=o.get('game') or find_game(),
                                         log=lambda *_: None)
            if not o.get('quiet'):
                _message('Loveless VEIN Manager was uninstalled. Mods in the game were %s.\nYour data folder (backups) is '
                         'kept:\n%s' % ('removed' if o.get('remove-mods') else 'left as they are', data.root))
            if leftover:
                install.after_exit('rmdir /s /q "%s"' % leftover)       # last step: the folder goes once we have exited
            return 0
        if o.get('register-nxm'):
            install.register_nxm_handler(data)
            return 0
        if o.get('unregister-nxm'):
            install.unregister_nxm_handler(data)
            return 0
    except Exception as e:                                    # noqa: BLE001
        _message('Setup failed: %s' % e, error=True)
        return 1
    return 0


def _console():
    """The exe is a windowed program: for CLI use, write to a redirected handle or the parent console."""
    if sys.stdout is not None:
        return
    import ctypes, io, msvcrt, os
    k = ctypes.windll.kernel32
    for name, std in (('stdout', -11), ('stderr', -12)):
        h = k.GetStdHandle(std)
        stream = None
        if h not in (0, -1, None):
            try:
                stream = io.TextIOWrapper(io.FileIO(msvcrt.open_osfhandle(h, os.O_WRONLY), 'w'), 'utf-8', line_buffering=True)
            except OSError:
                stream = None
        if stream is None and k.AttachConsole(-1) or (stream is None and k.GetConsoleWindow()):
            stream = open('CONOUT$', 'w', encoding='utf-8', buffering=1)
        setattr(sys, name, stream or open(os.devnull, 'w'))


def _unexpected(argv):
    """A command failed in a way it doesn't handle: say so and keep the details in <data>\\logs\\errors.txt, as the window
    does. The windowed exe would otherwise show PyInstaller's 'Unhandled exception' box and wait. -> exit code 1."""
    import os, time, traceback
    from .core import DataRoot
    e = sys.exc_info()[1]
    text = traceback.format_exc()
    where = None
    try:
        where = os.path.join(DataRoot(_opts(argv).get('data')).root, 'logs', 'errors.txt')
        os.makedirs(os.path.dirname(where), exist_ok=True)
        with open(where, 'a', encoding='utf-8') as fh:
            fh.write('--- %s  vmm %s\n%s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), ' '.join(a for a in argv if a in CLI_COMMANDS), text))
    except Exception:                                         # noqa: BLE001  the message below still goes out
        where = None
    msg = 'error: %s (%s)' % (e, 'details in %s' % where if where else 'the details could not be written down')
    print(msg, file=sys.stderr) if sys.stderr else _message(msg, error=True)
    return 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if any(a in SETUP_FLAGS for a in argv):
        return setup(argv)
    cli_mode = any(a in CLI_COMMANDS for a in argv)
    if cli_mode:
        _console()
    from . import engine
    try:
        engine._ensure_path()
    except ImportError as e:                                  # a source checkout without the console beside it: say so before anything starts
        print(e, file=sys.stderr) if sys.stderr else _message(str(e), error=True)
        return 1
    if cli_mode:
        from . import cli
        try:
            return cli.main(argv)
        except Exception:                                     # noqa: BLE001  never PyInstaller's raw crash box
            return _unexpected(argv)
    o = _opts(argv)
    from .gui import run
    return run(o.get('data'), o.get('game'), o.get('set'))


if __name__ == '__main__':
    sys.exit(main())
