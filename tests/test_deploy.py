# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
import json, os, shutil
import pytest
from conftest import make_zip, write
from vmm import deploy as D
from vmm.core import GuardError, sha256_file
from vmm.deploy import DeployError, Ledger, Target, apply, make_plan, recover, undo, verify
from vmm.library import Library
from vmm.manifest import ModSet, build_targets

M = 'Vein/Binaries/Win64/ue4ss/Mods/'


def snapshot(game):
    out = {}
    for d, dirs, files in os.walk(game):
        rel = os.path.relpath(d, game).replace('\\', '/')
        out['dir:' + rel] = None
        for f in files:
            out[(rel + '/' + f).lower()] = sha256_file(os.path.join(d, f))
    return out


def modset(tmp_path, mods, retire=()):
    arch = tmp_path / 'arch'
    entries = []
    for i, (mid, files) in enumerate(mods.items()):
        make_zip(str(arch / (mid + '.zip')), files)
        entries.append({'id': mid, 'name': mid, 'version': '1', 'status': 'install', 'batch': i + 1, 'archive': mid + '.zip'})
    return ModSet({'schema': 1, 'name': 't', 'mods': entries, 'retire': list(retire)}), str(arch)


def deploy_ids(ms, arch, data, game, ids, retire=()):
    lib = Library(data)
    for mid in ids:
        m = ms.by_id[mid]
        lib.import_archive(ms.find_archive(m, [arch]), m['id'], m['version'])
    t, _ = build_targets(ms, ids, lib)
    p = make_plan(game, t, Ledger(data, game), label='t', retire=retire)
    return p, (apply(p, data, p.hash(), check_process=False) if not p.empty else None)


def test_apply_then_undo_restores_the_folder_exactly(tmp_path, game, data):
    original = os.path.join(game, *(M + 'shared/common.lua').split('/'))
    write(original, b'pre-existing shared file')
    before = snapshot(game)
    ms, arch = modset(tmp_path, {'alpha': {'Alpha/Scripts/main.lua': 'print(1)', 'shared/common.lua': 'new shared'},
                                 'pk': {'Thing_P.pak': b'PAK'}})
    p, tid = deploy_ids(ms, arch, data, game, ['alpha', 'pk'])
    assert tid and os.path.isfile(os.path.join(game, *(M + 'Alpha/enabled.txt').split('/')))      # generated
    assert open(original, 'rb').read() == b'new shared'
    assert [o for o in p.ops if o.replaces_unmanaged][0].rel.endswith('shared/common.lua')
    led = Ledger(data, game)
    assert led.mods() == {'alpha': 3, 'pk': 1}
    assert verify(data, game) == {'ok': 4, 'changed': [], 'missing': []}
    undo(data, game, check_process=False)
    assert snapshot(game) == before
    assert Ledger(data, game).files == {}


def test_replan_is_empty_and_update_then_undo_returns_previous_version(tmp_path, game, data):
    ms, arch = modset(tmp_path, {'alpha': {'Alpha/Scripts/main.lua': 'v1'}})
    deploy_ids(ms, arch, data, game, ['alpha'])
    lib = Library(data)
    t, _ = build_targets(ms, ['alpha'], lib)
    assert make_plan(game, t, Ledger(data, game)).empty
    main = os.path.join(game, *(M + 'Alpha/Scripts/main.lua').split('/'))
    make_zip(str(tmp_path / 'v2.zip'), {'Alpha/Scripts/main.lua': 'v2'})
    lib.import_archive(str(tmp_path / 'v2.zip'), 'alpha', '2')
    ms.by_id['alpha']['version'] = '2'
    t, _ = build_targets(ms, ['alpha'], lib)
    p = make_plan(game, t, Ledger(data, game))
    assert [o.reason for o in p.ops] == ['update']
    apply(p, data, p.hash(), check_process=False)
    assert open(main).read() == 'v2'
    undo(data, game, check_process=False)
    assert open(main).read() == 'v1'
    assert Ledger(data, game).files[(M + 'Alpha/Scripts/main.lua').lower()]['sha256'] == sha256_file(main)


def test_approval_must_match_the_plan(tmp_path, game, data):
    ms, arch = modset(tmp_path, {'alpha': {'Alpha/Scripts/main.lua': 'x'}})
    lib = Library(data)
    lib.import_archive(os.path.join(arch, 'alpha.zip'), 'alpha', '1')
    t, _ = build_targets(ms, ['alpha'], lib)
    p = make_plan(game, t, Ledger(data, game))
    with pytest.raises(DeployError):
        apply(p, data, 'deadbeefdeadbeef', check_process=False)
    assert not os.path.exists(os.path.join(game, *(M + 'Alpha').split('/')))


def test_vortex_guard_blocks_all_three_folders(tmp_path, game, data):
    ms, arch = modset(tmp_path, {'alpha': {'Alpha/Scripts/main.lua': 'x'}})
    for folder in ('Vein/Binaries/Win64/ue4ss/Mods', 'Vein/Binaries/Win64', 'Vein/Content/Paks/~mods'):
        v = os.path.join(game, *folder.split('/'), 'vortex.deployment.vein.json')
        write(v, '{}')
        with pytest.raises(GuardError):
            deploy_ids(ms, arch, data, game, ['alpha'])
        os.remove(v)
    deploy_ids(ms, arch, data, game, ['alpha'])


def test_drift_blocks_overwrite_and_undo_leaves_changed_files(tmp_path, game, data):
    ms, arch = modset(tmp_path, {'alpha': {'Alpha/Scripts/main.lua': 'v1', 'Alpha/Scripts/config.lua': 'C = 1'}})
    deploy_ids(ms, arch, data, game, ['alpha'])
    cfg = os.path.join(game, *(M + 'Alpha/Scripts/config.lua').split('/'))
    write(cfg, 'C = 2 -- edited by hand')
    assert verify(data, game)['changed'] == [M + 'Alpha/Scripts/config.lua']
    p = make_plan(game, [], Ledger(data, game))           # uninstall everything
    assert any(o.drift for o in p.ops)
    with pytest.raises(DeployError):
        apply(p, data, p.hash(), check_process=False)
    tid, skipped = undo(data, game, check_process=False)
    assert skipped == [M + 'Alpha/Scripts/config.lua']
    assert open(cfg).read() == 'C = 2 -- edited by hand'


def test_interrupted_apply_rolls_back(tmp_path, game, data, monkeypatch):
    write(os.path.join(game, *(M + 'B/Scripts/main.lua').split('/')), 'user file')
    before = snapshot(game)
    ms, arch = modset(tmp_path, {'alpha': {'A/Scripts/main.lua': 'a', 'B/Scripts/main.lua': 'b', 'C/Scripts/main.lua': 'c'}})
    calls = {'n': 0}
    real = D.atomic_copy

    def flaky(src, dst):
        calls['n'] += 1
        if calls['n'] == 3:
            raise OSError('disk full')
        return real(src, dst)
    monkeypatch.setattr(D, 'atomic_copy', flaky)
    with pytest.raises(OSError):
        deploy_ids(ms, arch, data, game, ['alpha'])
    monkeypatch.setattr(D, 'atomic_copy', real)
    assert snapshot(game) == before
    assert Ledger(data, game).files == {}
    assert recover(data, game) is None                     # already rolled back, nothing pending


def test_recover_after_a_hard_crash(tmp_path, game, data):
    """Simulate a power cut: journal says begin + one op, no 'done', ledger saved mid-way."""
    ms, arch = modset(tmp_path, {'alpha': {'A/Scripts/main.lua': 'a'}})
    deploy_ids(ms, arch, data, game, ['alpha'])
    led = Ledger(data, game)
    tid = led.txns[-1]['id']
    led.txns = []                                          # as if 'done' was never recorded
    led.save()
    jr = os.path.join(data.ledger, 'txns', tid + '.jsonl')
    lines = [l for l in open(jr, encoding='utf-8') if '"done"' not in l]
    open(jr, 'w', encoding='utf-8').writelines(lines)
    assert recover(data, game) == tid
    assert not os.path.exists(os.path.join(game, *(M + 'A/Scripts/main.lua').split('/')))
    assert Ledger(data, game).files == {}


def test_conflicts_loader_only_and_retire(tmp_path, game, data):
    leftover = os.path.join(game, *(M + 'OldMod/dlls/main.dll').split('/'))
    write(leftover, b'old')
    ms, arch = modset(tmp_path, {'one': {'X/Scripts/main.lua': 'one', 'mods.txt': 'evil'},
                                 'two': {'X/Scripts/main.lua': 'two'}})
    lib = Library(data)
    for mid in ('one', 'two'):
        lib.import_archive(os.path.join(arch, mid + '.zip'), mid, '1')
    ms.by_id['one']['map'] = {'mods.txt': M + 'mods.txt'}
    t, _ = build_targets(ms, ['one', 'two'], lib)
    p = make_plan(game, t, Ledger(data, game), retire=[M + 'OldMod'])
    text = ' | '.join(p.conflicts)
    assert 'only the UE4SS package' in text and 'one and two both ship' in text
    apply(p, data, p.hash(), check_process=False)
    assert open(os.path.join(game, *(M + 'X/Scripts/main.lua').split('/'))).read() == 'two'
    assert not os.path.exists(os.path.dirname(os.path.dirname(leftover)))     # retired, empty folders pruned
    assert not os.path.exists(os.path.join(game, *(M + 'mods.txt').split('/')))
    undo(data, game, check_process=False)
    assert open(leftover, 'rb').read() == b'old'


def test_full_uninstall_restores_originals(tmp_path, game, data):
    orig = os.path.join(game, 'Vein', 'Binaries', 'Win64', 'dwmapi.dll')
    write(orig, b'some other proxy')
    before = snapshot(game)
    ms, arch = modset(tmp_path, {'ue4ss-base': {'Vein/Binaries/Win64/dwmapi.dll': b'ue4ss proxy',
                                                'Vein/Binaries/Win64/ue4ss/UE4SS.dll': b'dll'},
                                 'alpha': {'A/Scripts/main.lua': 'a'}})
    deploy_ids(ms, arch, data, game, ['ue4ss-base'])
    deploy_ids(ms, arch, data, game, ['ue4ss-base', 'alpha'])
    assert open(orig, 'rb').read() == b'ue4ss proxy'
    p = make_plan(game, [], Ledger(data, game), label='uninstall all')
    apply(p, data, p.hash(), check_process=False)
    assert snapshot(game) == before


def test_undo_order_is_enforced(tmp_path, game, data):
    ms, arch = modset(tmp_path, {'a': {'A/Scripts/main.lua': 'a'}, 'b': {'B/Scripts/main.lua': 'b'}})
    deploy_ids(ms, arch, data, game, ['a'])
    first = Ledger(data, game).txns[-1]['id']
    deploy_ids(ms, arch, data, game, ['a', 'b'])
    with pytest.raises(DeployError):
        undo(data, game, first, check_process=False)
    undo(data, game, check_process=False)
    undo(data, game, check_process=False)
    assert Ledger(data, game).files == {}


def test_vortex_staging_manifest_blocks(tmp_path, game, data):
    ms, arch = modset(tmp_path, {'alpha': {'Alpha/Scripts/main.lua': 'x'}})
    st = os.path.join(os.environ['APPDATA'], 'Vortex', 'vein', 'mods', 'vortex.deployment.msgpack')
    write(st, b'\x80')
    with pytest.raises(GuardError):
        deploy_ids(ms, arch, data, game, ['alpha'])
    os.remove(st)
    deploy_ids(ms, arch, data, game, ['alpha'])


def test_ue4ss_package_gets_no_generated_enabled_txt(tmp_path, data):
    ms, arch = modset(tmp_path, {'ue4ss-x': {'Vein/Binaries/Win64/ue4ss/Mods/SplitScreenMod/Scripts/main.lua': 'x',
                                             'Vein/Binaries/Win64/ue4ss/Mods/mods.txt': 'SplitScreenMod : 0'}})
    ms.by_id['ue4ss-x']['kind'] = 'ue4ss'
    lib = Library(data)
    lib.import_archive(os.path.join(arch, 'ue4ss-x.zip'), 'ue4ss-x', '1')
    t, _ = build_targets(ms, ['ue4ss-x'], lib)
    assert not any(x.rel.endswith('enabled.txt') for x in t)


def _leave_out(tmp_path, game, data):
    """'alpha' replaced an older extra.lua (origin), then extra.lua is excluded while alpha stays on."""
    old = os.path.join(game, *(M + 'Alpha/Scripts/extra.lua').split('/'))
    write(old, b'old copy from before the manager')
    before = snapshot(game)
    ms, arch = modset(tmp_path, {'alpha': {'Alpha/Scripts/main.lua': 'a', 'Alpha/Scripts/extra.lua': 'new'},
                                 'beta': {'B/Scripts/main.lua': 'b'}})
    deploy_ids(ms, arch, data, game, ['alpha', 'beta'])
    with_extra = snapshot(game)
    ms.by_id['alpha']['exclude'] = ['*extra.lua']
    p, _ = deploy_ids(ms, arch, data, game, ['alpha', 'beta'])
    assert [(o.kind, o.hold) for o in p.ops] == [('delete', True)] and 'stays in the backups' in p.text()
    return old, before, with_extra, ms, arch


def test_left_out_file_is_removed_not_replaced_by_the_old_one(tmp_path, game, data):
    old, before, _, ms, arch = _leave_out(tmp_path, game, data)
    assert not os.path.exists(old)
    assert deploy_ids(ms, arch, data, game, ['alpha', 'beta'])[0].empty          # settled: no op on the next plan
    p, _ = deploy_ids(ms, arch, data, game, ['beta'])                            # the mod goes: the old file comes back
    assert open(old, 'rb').read() == b'old copy from before the manager'
    assert Ledger(data, game).held == {}
    undo(data, game, check_process=False)
    assert not os.path.exists(old) and len(Ledger(data, game).held) == 1
    p = make_plan(game, [], Ledger(data, game), label='uninstall all')
    apply(p, data, p.hash(), check_process=False)
    assert snapshot(game) == before


def test_undo_of_leaving_out_and_putting_back_in(tmp_path, game, data):
    old, before, with_extra, ms, arch = _leave_out(tmp_path, game, data)
    undo(data, game, check_process=False)
    assert snapshot(game) == with_extra and Ledger(data, game).held == {}
    deploy_ids(ms, arch, data, game, ['alpha', 'beta'])
    ms.by_id['alpha'].pop('exclude')
    deploy_ids(ms, arch, data, game, ['alpha', 'beta'])                          # shipped again: still knows the original
    assert open(old, 'rb').read() == b'new' and Ledger(data, game).held == {}
    p = make_plan(game, [], Ledger(data, game))
    apply(p, data, p.hash(), check_process=False)
    assert snapshot(game) == before


def test_restore_never_overwrites_a_newer_file(tmp_path, game, data):
    old, _, _, ms, arch = _leave_out(tmp_path, game, data)
    write(old, b'put here by hand later')
    p = make_plan(game, [], Ledger(data, game))
    apply(p, data, p.hash(), check_process=False)
    assert open(old, 'rb').read() == b'put here by hand later' and Ledger(data, game).held == {}


def test_failed_apply_puts_held_originals_back_on_record(tmp_path, game, data, monkeypatch):
    old, _, _, ms, arch = _leave_out(tmp_path, game, data)
    before, held = snapshot(game), Ledger(data, game).held
    monkeypatch.setattr(D, '_prune_dirs', lambda *a: (_ for _ in ()).throw(OSError('boom')))
    p = make_plan(game, [], Ledger(data, game))
    with pytest.raises(OSError):
        apply(p, data, p.hash(), check_process=False)
    monkeypatch.undo()
    recover(data, game)
    assert snapshot(game) == before and Ledger(data, game).held == held


@pytest.mark.skipif(os.name != 'nt', reason='Windows only')
def test_the_real_process_check(vein):
    assert vein.real('explorer.exe') and not vein.real('no-such-program-vmm.exe')


def test_apply_and_undo_refuse_while_vein_runs(tmp_path, game, data, vein):
    ms, arch = modset(tmp_path, {'alpha': {'Alpha/Scripts/main.lua': 'x'}})
    deploy_ids(ms, arch, data, game, ['alpha'])
    vein.running = True
    p = make_plan(game, [], Ledger(data, game))
    for write_it in (lambda: apply(p, data, p.hash()), lambda: undo(data, game)):
        with pytest.raises(GuardError, match='VEIN is running'):
            write_it()
    assert verify(data, game)['ok'] == 2
