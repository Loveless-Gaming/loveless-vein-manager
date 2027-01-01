# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds the program from this source with PyInstaller: build/program/LovelessVein, a folder with LovelessVein.exe in it.
Usage: python tools/build_program.py [loveless-console folder] [--out=FOLDER]
Without a folder it uses the one in VMM_CONSOLE, or a clone called loveless-console beside this project.
What comes out never updates itself (the updater is left out) and uses no Nexus API key."""
import os, shutil, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = 'LovelessVein'
TEXTS = ('README.txt', 'LICENSE.txt', 'THIRD-PARTY-NOTICES.txt')
NEVER = ('data-root.txt', 'nexus-testing.txt', 'nexus.key', 'update-keys.json', 'curated')      # not in a build that others get


GATE = ('frozen', 'vmm_testing_build')       # what vmm.nexus.keyed_downloads must ask before nexus-testing.txt counts in a built program


def _codes(code):
    yield code
    for c in code.co_consts:
        if hasattr(c, 'co_code'):
            yield from _codes(c)


def gate_missing(code):
    """Which of GATE the compiled vmm.nexus module does not check in keyed_downloads (all of it if that function is gone)."""
    fn = next((c for c in _codes(code) if c.co_name == 'keyed_downloads'), None)
    have = set(fn.co_consts) | set(fn.co_names) if fn else set()
    return [g for g in GATE if g not in have]


def packed_module(exe, name):
    """The code object of a module packed into a built exe, as the program will run it. None if it is not in there."""
    import marshal
    from PyInstaller.archive.readers import CArchiveReader
    arc = CArchiveReader(exe)
    for entry, info in arc.toc.items():
        if info[-1] == 'z':
            pyz = arc.open_embedded_archive(entry)
            if name in pyz.toc:
                code = pyz.extract(name)
                return marshal.loads(code) if isinstance(code, bytes) else code
    return None


def check_gate(exe):
    """'' if the built program has the Nexus key gate, else why not. Old builds (0.4.3 to 0.6.1) were made before the gate
    and let an empty nexus-testing.txt turn on personal-key mode (audit 2026-12-31, P1-5)."""
    code = packed_module(exe, 'vmm.nexus')
    if code is None:
        return 'vmm.nexus is not packed into %s' % exe
    missing = gate_missing(code)
    return 'the packed vmm.nexus does not check %s: nexus-testing.txt would switch on a personal key' % ', '.join(missing) if missing else ''


def make(console, out, env=None):
    """Build <out>/LovelessVein and put the texts and licences in. -> its folder. tools of our own use this too."""
    app = os.path.join(out, NAME)
    if os.path.isdir(app) and os.listdir(app) and not os.path.isfile(os.path.join(app, NAME + '.exe')):
        sys.exit('%s holds something else. Choose another --out.' % app)
    shutil.rmtree(app, ignore_errors=True)
    subprocess.run([sys.executable, '-m', 'PyInstaller', NAME + '.spec', '--noconfirm', '--distpath', out, '--workpath', os.path.join(out, 'work'),
                    '--log-level', 'WARN'], cwd=ROOT, check=True, env=dict(os.environ if env is None else env, VMM_CONSOLE=console))
    bad = check_gate(os.path.join(app, NAME + '.exe'))
    if bad:
        sys.exit('This build must not be used: %s.' % bad)
    for f in TEXTS:
        shutil.copy2(os.path.join(ROOT, 'release', f), app)
    shutil.copytree(os.path.join(ROOT, 'release', 'licences'), os.path.join(app, 'licences'))
    return app


def main(args):
    sys.path.insert(0, ROOT)
    from vmm import engine
    if os.name != 'nt':
        sys.exit('VEIN and this program are for Windows; the build only works there.')
    out = next((a[6:] for a in args if a.startswith('--out=')), os.path.join(ROOT, 'build', 'program'))
    given = [a for a in args if not a.startswith('--')]
    console = os.path.abspath(given[0]) if given else engine.folder()
    if not console or not os.path.isdir(os.path.join(console, 'loveless_console')):
        sys.exit(engine.MISSING % os.path.join(os.path.dirname(ROOT), 'loveless-console'))
    try:
        import PyInstaller, PySide6                             # noqa: F401
    except ImportError as e:
        sys.exit('%s is missing. First: python -m pip install -r requirements.txt' % e.name)
    env = {k: v for k, v in os.environ.items() if k not in ('VMM_UPDATE_KEYS', 'VMM_TESTING')}      # no updater, no Nexus key
    app = make(console, os.path.abspath(out), env)
    bad = [os.path.join(d, f) for d, _, fs in os.walk(app) for f in fs if any(n in f.lower() for n in NEVER)]
    if bad:
        sys.exit('These files must not be in a build:\n  ' + '\n  '.join(bad))
    print('Built: ' + os.path.join(app, NAME + '.exe'))


if __name__ == '__main__':
    main(sys.argv[1:])
