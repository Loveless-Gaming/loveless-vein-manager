# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""The built program, not only the source, must keep nexus-testing.txt from switching on a personal Nexus key
(audit 2026-12-31, P1-5: builds 0.4.3 to 0.6.1 were made before the gate). tools/build_program.py refuses a build whose packed
vmm.nexus lacks it; these tests check that refusal on packed programs, one with the gate and one without.
Set VMM_BUILT to a built LovelessVein folder to check that real build too."""
import os, sys
import pytest
from conftest import ROOT

sys.path.insert(0, os.path.join(ROOT, 'tools'))
import build_program as B                                    # noqa: E402

NEXUS = os.path.join(ROOT, 'vmm', 'nexus.py')
GATE_LINE = "    if getattr(sys, 'frozen', False) and not getattr(sys, 'vmm_testing_build', False):\n        return False\n"


def _source(gate=True):
    src = open(NEXUS, encoding='utf-8').read()
    assert GATE_LINE in src, 'the gate in vmm/nexus.py changed: update GATE_LINE here and B.GATE'
    return src if gate else src.replace(GATE_LINE, '')


def _packed(tmp_path, src, name='vmm.nexus'):
    """A program packed the way PyInstaller packs LovelessVein.exe: a CArchive with the modules in an embedded PYZ."""
    pytest.importorskip('PyInstaller', reason='PyInstaller builds the program; without it nothing can be built or checked')
    from PyInstaller.archive.writers import CArchiveWriter, ZlibArchiveWriter
    code = compile(src, 'vmm/nexus.py', 'exec', optimize=2)              # as LovelessVein.spec: optimize=2
    pyz = str(tmp_path / 'PYZ.pyz')
    ZlibArchiveWriter(pyz, [(name, NEXUS, 'PYMODULE')], code_dict={name: code})
    exe = str(tmp_path / 'LovelessVein.exe')
    CArchiveWriter(exe, [('PYZ.pyz', pyz, False, 'z')], pylib_name='')
    return exe


def test_the_source_has_the_gate():
    assert B.gate_missing(compile(_source(), 'nexus.py', 'exec', optimize=2)) == []


def test_a_packed_program_with_the_gate_passes(tmp_path):
    assert B.check_gate(_packed(tmp_path, _source())) == ''


def test_a_packed_program_without_the_gate_is_refused(tmp_path):
    """What 0.6.1 looked like inside: the same function without the frozen / testing-build check."""
    why = B.check_gate(_packed(tmp_path, _source(gate=False)))
    assert 'frozen' in why and 'vmm_testing_build' in why


def test_a_program_without_the_module_is_refused(tmp_path):
    assert 'not packed' in B.check_gate(_packed(tmp_path, 'x = 1', name='vmm.other'))


def test_make_refuses_a_build_without_the_gate(tmp_path, monkeypatch):
    """build_program.make, which build_release.py uses too, stops before the texts go in."""
    app = tmp_path / 'out' / B.NAME
    def fake_pyinstaller(*a, **k):
        app.mkdir(parents=True)
        os.replace(_packed(tmp_path, _source(gate=False)), str(app / (B.NAME + '.exe')))
    monkeypatch.setattr(B.subprocess, 'run', fake_pyinstaller)
    with pytest.raises(SystemExit, match='must not be used'):
        B.make('console', str(tmp_path / 'out'), env={})
    assert not (app / 'LICENSE.txt').exists()


@pytest.mark.skipif(not os.environ.get('VMM_BUILT'), reason='set VMM_BUILT to a built LovelessVein folder to check it')
def test_a_real_build_has_the_gate():
    assert B.check_gate(os.path.join(os.environ['VMM_BUILT'], B.NAME + '.exe')) == ''
