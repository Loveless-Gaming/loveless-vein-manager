# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
import os
import pytest
from conftest import write
from vmm import safemode
from vmm.core import GuardError


def test_enter_exit_restores(game, data):
    dw = os.path.join(game, 'Vein', 'Binaries', 'Win64', 'dwmapi.dll')
    pak = os.path.join(game, 'Vein', 'Content', 'Paks', '~mods', 'A_P.pak')
    write(dw, b'proxy')
    write(pak, b'pak')
    moved = safemode.enter(game, data, check_process=False)
    assert set(moved) == {'Vein/Binaries/Win64/dwmapi.dll', 'Vein/Content/Paks/~mods'}
    assert not os.path.exists(dw) and not os.path.exists(pak)
    assert safemode.active(data)
    assert safemode.enter(game, data, check_process=False) == moved        # idempotent
    safemode.exit(game, data, check_process=False)
    assert open(dw, 'rb').read() == b'proxy' and open(pak, 'rb').read() == b'pak'
    assert not safemode.active(data)


def test_exit_refuses_to_clobber(game, data):
    dw = os.path.join(game, 'Vein', 'Binaries', 'Win64', 'dwmapi.dll')
    write(dw, b'proxy')
    safemode.enter(game, data, check_process=False)
    write(dw, b'new thing')
    with pytest.raises(GuardError):
        safemode.exit(game, data, check_process=False)
    assert safemode.active(data)
