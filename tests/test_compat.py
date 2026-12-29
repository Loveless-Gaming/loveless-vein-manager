# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""What is known about a mod counts for one VEIN build and one version of the mod."""
from vmm.manifest import ModSet


def test_compat_is_per_build_and_version():
    ms = ModSet({'schema': 1, 'mods': [], 'game': {'builds': [{'name': 'H4', 'build': '2', 'exe_stamp': '0x6B2C0E06'}]},
                 'compat': {'0x6b2c0e06': {'tested': ['a@1'], 'checked': ['b@1'], 'off': {'c@1': 'needs an update'}}}})
    look = lambda i, v, s='0x6B2C0E06', **k: ms.compat(dict(k, id=i, version=v), s)
    assert look('a', '1') == ('tested', '') and look('b', '1') == ('checked', '') and look('c', '1') == ('off', 'needs an update')
    assert look('c', '2') == ('', '') and look('a', '1', '0x1') == ('', '')      # another version or build: not known
    assert look('d', '1', pinned_build='0x1')[0] == 'off'
    assert ms.build_info('0x6b2c0e06')['name'] == 'H4' and ms.build_info('0x1') is None
    assert ModSet({'schema': 1, 'mods': [], 'compat': {'0x1': {'tested': ['a']}}}).validate()
