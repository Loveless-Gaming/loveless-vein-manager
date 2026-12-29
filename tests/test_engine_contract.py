# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""The functions the manager uses from the VEIN Console engine. If the console changes these, this fails first."""
import inspect
from vmm import engine


def test_engine_surface():
    m = engine.vein_mods()
    for name in ('scan', 'findings', 'pak_blame', 'run_outcomes', 'mod_paks', 'native_logs', 'pe_stamp', 'parse_ini',
                 'parse_mods_txt', '_keys_in', '_mod_keys', '_norm_key', '_log_outcome'):
        assert callable(getattr(m, name)), name
    assert list(inspect.signature(m.findings).parameters)[:2] == ['sc', 'engine']
    assert m.GAME_KEYS == {'F5': 'VEIN quicksave', 'F8': 'VEIN quickload'}
    assert m._keys_in('RegisterKeyBind(Key.F7, {ModifierKey.CONTROL}, f)') == {'CTRL+F7'}
    assert hasattr(engine.scrub(), 'Scrubber')
    assert hasattr(engine.tail(), 'FileFollower')
