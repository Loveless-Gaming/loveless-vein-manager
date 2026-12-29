# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
import os, sys, zipfile
import pytest

os.environ.setdefault('QT_QPA_FONTDIR', os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts'))      # real letter widths offscreen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vmm.core import DataRoot, EXE, WIN64


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as fh:
        fh.write(data if isinstance(data, bytes) else data.encode())


@pytest.fixture
def game(tmp_path):
    """A fake VEIN install: the exe, an untouched vanilla file and an empty Mods folder."""
    g = tmp_path / 'Vein-game'
    write(str(g.joinpath(*WIN64, EXE)), b'MZ fake exe')
    write(str(g / 'Vein' / 'Content' / 'Paks' / 'Vein-Windows.pak'), b'vanilla pak')
    os.makedirs(g.joinpath(*WIN64, 'ue4ss', 'Mods'), exist_ok=True)
    return str(g)


@pytest.fixture(autouse=True)
def no_real_vortex(monkeypatch, tmp_path):
    """Tests never look at the real Vortex staging folder, nor at the real key store or saves."""
    monkeypatch.setenv('APPDATA', str(tmp_path / 'appdata'))
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'lad'))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """No test may reach a server: a real socket connection fails."""
    import socket
    def refuse(self, addr, *a):
        raise AssertionError('a test tried to connect to %r' % (addr,))
    monkeypatch.setattr(socket.socket, 'connect', refuse)


class FakeProcess:
    """What the tests answer to 'is VEIN running?': no, unless a test sets running = True."""
    running = False

    def __call__(self, name):
        return self.running


@pytest.fixture(autouse=True)
def vein(monkeypatch):
    """Tests never look at the real process list. Every module that imported process_running gets the fake."""
    import importlib, pkgutil, vmm
    from vmm import core
    fake, real = FakeProcess(), core.process_running
    fake.real = real
    for m in pkgutil.iter_modules(vmm.__path__):
        if m.name == '__main__' or m.name.startswith('gui') and 'PySide6' not in sys.modules:
            continue                                # the window modules are loaded (with Qt) by test_gui only
        mod = importlib.import_module('vmm.' + m.name)
        if getattr(mod, 'process_running', None) is real:
            monkeypatch.setattr(mod, 'process_running', fake)
    return fake


@pytest.fixture
def data(tmp_path):
    return DataRoot(str(tmp_path / 'data'))


def make_zip(path, files):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, 'w') as z:
        for name, body in files.items():
            z.writestr(name, body)
    return path


@pytest.fixture(autouse=True)
def no_hidden_errors(monkeypatch):
    """Qt only prints an error in a button's or signal's function and goes on, and a thread dies in silence. Here both fail the test."""
    import sys, threading, traceback
    seen = []
    monkeypatch.setattr(sys, 'excepthook', lambda t, e, tb: seen.append(''.join(traceback.format_exception(t, e, tb))))
    monkeypatch.setattr(threading, 'excepthook', lambda a: seen.append(''.join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback))))
    yield seen
    assert not seen, '\n'.join(seen)
