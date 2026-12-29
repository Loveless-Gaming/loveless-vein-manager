# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""The VEIN Console check engine (the loveless-console project), imported, never copied.

In a source checkout the console folder is named by VMM_CONSOLE, by the one line in console-path.txt, or is a clone called loveless-console
beside this project. In the frozen app PyInstaller has bundled the package. The functions used here are pinned by tests/test_engine_contract.py.
"""
import os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MISSING = """The check engine (loveless_console) was not found. It has its own project: https://github.com/Loveless-Gaming/loveless-console
Clone that beside this folder:
  git clone https://github.com/Loveless-Gaming/loveless-console "%s"
Or, if you have it somewhere else, name its folder in VMM_CONSOLE (the folder that holds the folder loveless_console)."""


def _named():
    try:
        with open(os.path.join(ROOT, 'console-path.txt'), encoding='utf-8') as fh:
            return fh.read().strip()
    except OSError:
        return ''


def folder():
    """The loveless-console checkout for this source tree, or None."""
    for cand in (os.environ.get('VMM_CONSOLE'), _named(), os.path.join(os.path.dirname(ROOT), 'loveless-console')):
        if cand and os.path.isdir(os.path.join(cand, 'loveless_console')):
            return os.path.abspath(cand)
    return None


def _ensure_path():
    try:
        import loveless_console  # noqa: F401
        return
    except ImportError:
        pass
    found = folder() if not getattr(sys, 'frozen', False) else None
    if not found:
        raise ImportError(MISSING % os.path.join(os.path.dirname(ROOT), 'loveless-console'))
    sys.path.insert(0, found)


def vein_mods():
    """loveless_console.games.vein.mods: scan(), findings(), pak_blame(), run_outcomes(), _keys_in(), pe_stamp() ..."""
    _ensure_path()
    from loveless_console.games.vein import mods
    return mods


def console_paths():
    _ensure_path()
    from loveless_console.core import paths
    return paths


def scrub():
    _ensure_path()
    from loveless_console.core import scrub as s
    return s


def signing():
    """The check of a signed update.json, shared with the Loveless Mod Console."""
    _ensure_path()
    from loveless_console.core import signing as s
    return s


def tail():
    _ensure_path()
    from loveless_console.core import tail as t
    return t


def console_version():
    _ensure_path()
    import loveless_console
    return getattr(loveless_console, 'VERSION', '?')
