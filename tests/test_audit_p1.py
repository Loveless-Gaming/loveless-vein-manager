# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Red-first tests for the 2026-12-31 audits' P1 findings (damaged records, crash recovery order)."""
import glob, json, os
import pytest
from conftest import write
from test_deploy import M, deploy_ids, modset
from vmm.deploy import DeployError, Ledger, apply, make_plan, recover, verify


def test_apply_after_a_crash_keeps_what_recovery_did(tmp_path, game, data):
    """Whole Hub sweep 10: apply loaded the ledger before recover() and saved the stale copy over the rollback."""
    ms, arch = modset(tmp_path, {'alpha': {'A/Scripts/main.lua': 'a'}, 'beta': {'B/Scripts/main.lua': 'b'}})
    deploy_ids(ms, arch, data, game, ['alpha'])
    led = Ledger(data, game)
    tid = led.txns[-1]['id']
    led.txns = []                                          # a power cut before 'done'
    led.save()
    jr = os.path.join(data.ledger, 'txns', tid + '.jsonl')
    lines = [l for l in open(jr, encoding='utf-8') if '"done"' not in l]
    open(jr, 'w', encoding='utf-8').writelines(lines)
    from vmm.library import Library
    from vmm.manifest import build_targets
    lib = Library(data)
    lib.import_archive(ms.find_archive(ms.by_id['beta'], [arch]), 'beta', '1')
    t, _ = build_targets(ms, ['alpha', 'beta'], lib)
    p = make_plan(game, t, Ledger(data, game), label='t')
    with pytest.raises(DeployError, match='plan again'):     # it recovers the crashed one first; the plan no longer fits
        apply(p, data, p.hash(), check_process=False)
    assert not os.path.exists(os.path.join(game, *(M + 'B/Scripts/main.lua').split('/')))
    led = Ledger(data, game)
    assert any(x['id'] == tid and x['state'] == 'rolled back' for x in led.txns)
    assert verify(data, game)['missing'] == []
    p = make_plan(game, t, Ledger(data, game), label='t')
    apply(p, data, p.hash(), check_process=False)
    assert verify(data, game) == {'ok': 4, 'changed': [], 'missing': []}         # two mods: main.lua and enabled.txt each


def test_a_damaged_ledger_stops_and_is_kept(tmp_path, game, data):
    ms, arch = modset(tmp_path, {'alpha': {'A/Scripts/main.lua': 'a'}})
    deploy_ids(ms, arch, data, game, ['alpha'])
    path = Ledger(data, game).path
    with open(path, 'a', encoding='utf-8') as fh:
        fh.write('garbage')
    led = Ledger(data, game)                               # the window can still open and show it
    assert led.damaged and led.files == {}
    with pytest.raises(DeployError, match="damaged"):
        led.save()
    with pytest.raises(DeployError, match="damaged"):
        deploy_ids(ms, arch, data, game, ["alpha"])
    assert open(path, encoding="utf-8").read().endswith("garbage")
    kept = glob.glob(path + '.damaged-*')
    assert kept and open(kept[0], encoding='utf-8').read().endswith('garbage')


def test_no_ledger_yet_is_fine(game, data):
    assert Ledger(data, game).files == {}


def test_a_damaged_state_file_keeps_safe_mode_on(tmp_path, game, data):
    ms, arch = modset(tmp_path, {'alpha': {'A/Scripts/main.lua': 'a'}})
    write(data.file('state.json'), '{"safe_mode": tr')
    with pytest.raises(DeployError, match='state'):
        deploy_ids(ms, arch, data, game, ['alpha'])
    assert not os.path.exists(os.path.join(game, *(M + 'A/Scripts/main.lua').split('/')))


def test_recover_leaves_a_damaged_record_alone(tmp_path, game, data):
    ms, arch = modset(tmp_path, {'alpha': {'A/Scripts/main.lua': 'a'}})
    deploy_ids(ms, arch, data, game, ['alpha'])
    led = Ledger(data, game)
    path, tid = led.path, led.txns[-1]['id']
    jr = os.path.join(data.ledger, 'txns', tid + '.jsonl')              # as if 'done' never came: recover would roll back
    open(jr, 'w', encoding='utf-8').writelines([l for l in open(jr, encoding='utf-8') if '"done"' not in l])
    open(path, 'w', encoding='utf-8').write('{"files":')
    assert recover(data, game) is None
    assert open(path, encoding='utf-8').read() == '{"files":'
    assert os.path.exists(os.path.join(game, *(M + 'A/Scripts/main.lua').split('/')))


def test_retire_clean_up_does_not_walk_through_a_junction(tmp_path, game, data):
    """0.7.1 audit P2-1: empty folders behind a junction in a retired folder were removed, outside the game."""
    import subprocess
    outside = tmp_path / 'outside' / 'empty1' / 'empty2'
    outside.mkdir(parents=True)
    old = os.path.join(game, *(M + 'OldMod').split('/'))
    os.makedirs(old)
    subprocess.run(['cmd', '/c', 'mklink', '/J', os.path.join(old, 'J'), str(tmp_path / 'outside')], check=True, capture_output=True)
    ms, arch = modset(tmp_path, {'alpha': {'A/Scripts/main.lua': 'a'}})
    deploy_ids(ms, arch, data, game, ['alpha'], retire=[M + 'OldMod'])
    assert outside.is_dir()


def test_safe_mode_ends_in_the_folder_it_started_in(tmp_path, game, data):
    """Whole Hub sweep: safemode.exit used the folder it was given, not the one recorded at enter."""
    from vmm import safemode
    dw = os.path.join(game, 'Vein', 'Binaries', 'Win64', 'dwmapi.dll')
    write(dw, b'proxy')
    safemode.enter(game, data, check_process=False)
    other = str(tmp_path / 'other-copy')
    os.makedirs(os.path.join(other, 'Vein', 'Binaries', 'Win64'))
    safemode.exit(other, data, check_process=False)
    assert open(dw, 'rb').read() == b'proxy' and not safemode.active(data)


def test_fix_0_is_refused(tmp_path, game, data, capsys):
    """Whole Hub sweep: 'fix 0' acted on the last finding (F[-1])."""
    from vmm import cli
    with pytest.raises(SystemExit) as e:
        cli.main(['--data', data.root, 'fix', '0', '--game', game])
    assert 'no finding 0' in str(e.value.code) and 'applied' not in capsys.readouterr().out


def test_the_public_readme_says_how_many_update_tests_skip():
    """0.7.1 audit P2-6 (was P1-12): the README said 'the tests for signed updates are skipped', but nearly every test in
    test_update.py needs the private signer, zip-safety and rollback included."""
    import ast, re
    here = os.path.dirname(os.path.abspath(__file__))
    tree = ast.parse(open(os.path.join(here, 'test_update.py'), encoding='utf-8').read())
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    args = {f.name: {a.arg for a in f.args.args} for f in funcs}
    needs = {'signer'}
    while True:                                                # fixtures in the file that lead to the signer
        more = {n for n, a in args.items() if not n.startswith('test_') and a & needs} - needs
        if not more:
            break
        needs |= more
    import subprocess, sys
    out = subprocess.run([sys.executable, '-m', 'pytest', '--collect-only', '-q', '-p', 'no:cacheprovider',
                          os.path.join(here, 'test_update.py')], capture_output=True, text=True, cwd=os.path.dirname(here)).stdout
    tests = [l.split('::')[1].split('[')[0] for l in out.splitlines() if '::' in l]       # parametrized cases count one by one
    skip = [n for n in tests if args[n] & needs]
    src = os.path.join(here, '..', 'release-page', 'repo', 'README.md')                # in the public copy: its own README
    readme = open(src if os.path.isfile(src) else os.path.join(here, '..', 'README.md'), encoding='utf-8').read()
    m = re.search(r'(\d+) of the (\d+) tests in `tests/test_update.py`', readme)
    assert m and (int(m.group(1)), int(m.group(2))) == (len(skip), len(tests)), (len(skip), len(tests))


def test_a_locked_ledger_is_not_called_damaged(tmp_path, game, data, monkeypatch):
    from vmm import core
    ms, arch = modset(tmp_path, {'alpha': {'A/Scripts/main.lua': 'a'}})
    deploy_ids(ms, arch, data, game, ['alpha'])
    path = Ledger(data, game).path
    real = core.patient
    monkeypatch.setattr(core, 'patient', lambda fn, *a, **k: (_ for _ in ()).throw(PermissionError(13, 'in use')))
    led = Ledger(data, game)
    monkeypatch.setattr(core, 'patient', real)
    assert 'right now' in led.damaged and not glob.glob(path + '.damaged-*')
    with pytest.raises(DeployError):
        led.save()


def test_valid_json_that_is_not_a_record_counts_as_empty(game, data):
    open(Ledger(data, game).path, 'w', encoding='utf-8').write('null')
    led = Ledger(data, game)
    assert led.files == {} and not led.damaged


def test_no_module_saves_over_a_damaged_state_file(tmp_path, game, data):
    """The state guard only helps if nothing else replaces the file first: session, safe mode and the update check."""
    from vmm import checks, safemode
    from vmm.session import Session
    from test_session import setup_set
    write(data.file('state.json'), '{"safe_mode": {"moved": ["x"]}, "prof')
    raw = open(data.file('state.json'), 'rb').read()
    ses = Session(game, data, setup_set(tmp_path))
    checks.update_findings(game, data)
    with pytest.raises(ValueError, match='damaged'):
        ses.set_profile(['homestead'])
    with pytest.raises(ValueError, match='damaged'):
        safemode.enter(game, data, check_process=False)
    assert open(data.file('state.json'), 'rb').read() == raw


def test_safe_mode_renames_nothing_over_a_damaged_state_file(game, data):
    from vmm import safemode
    dw = os.path.join(game, 'Vein', 'Binaries', 'Win64', 'dwmapi.dll')
    write(dw, b'proxy')
    write(data.file('state.json'), '{"bro')
    with pytest.raises(ValueError, match='damaged'):
        safemode.enter(game, data, check_process=False)
    assert open(dw, 'rb').read() == b'proxy'


def test_undo_over_a_damaged_state_file_changes_nothing(tmp_path, game, data):
    """0.7.2 audit P1-A: deploy.undo checked only the ledger, so Undo rolled the game back and then failed on the state file."""
    ms, arch = modset(tmp_path, {'alpha': {'A/Scripts/main.lua': 'a'}})
    deploy_ids(ms, arch, data, game, ['alpha'])
    placed = os.path.join(game, *(M + 'A/Scripts/main.lua').split('/'))
    write(data.file('state.json'), '{"safe_mode": tr')
    raw = open(data.file('state.json'), 'rb').read()
    from vmm.deploy import undo
    with pytest.raises(DeployError, match='state'):
        undo(data, game, check_process=False)
    assert os.path.exists(placed)                          # the mod is still in the game
    assert Ledger(data, game).txns[-1]['state'] == 'done'  # and still recorded as applied
    assert open(data.file('state.json'), 'rb').read() == raw


def test_cli_undo_over_a_damaged_state_file_is_an_error_not_a_crash(tmp_path, game, data, capsys):
    """0.7.2 audit P1-A: 'vmm undo' ended in an unhandled Damaged, which the windowed exe shows as a crash dialog."""
    ms, arch = modset(tmp_path, {'alpha': {'A/Scripts/main.lua': 'a'}})
    deploy_ids(ms, arch, data, game, ['alpha'])
    write(data.file('state.json'), '{"bro')
    from vmm import cli
    assert cli.main(['--data', data.root, 'undo', '--game', game]) == 2
    err = capsys.readouterr().err
    assert 'state file' in err and 'Nothing was undone' in err
    assert os.path.exists(os.path.join(game, *(M + 'A/Scripts/main.lua').split('/')))


def test_cli_saving_over_a_damaged_state_file_is_an_error_not_a_crash(tmp_path, game, data, capsys):
    """An empty plan applies nothing, so deploy.apply returns before its state check and only the selection is saved:
    that save must be refused with the manager's own message, not an unhandled Damaged."""
    ms, arch = modset(tmp_path, {'alpha': {'A/Scripts/main.lua': 'a'}})
    deploy_ids(ms, arch, data, game, ['alpha'])
    write(data.file('state.json'), '{"bro')
    from vmm.session import Session
    from vmm.core import Damaged
    from vmm.deploy import make_plan
    ses = Session(game, data)
    p = make_plan(game, [], ses.ledger(), label='t')
    p.ops = []                                             # nothing to change in the game
    with pytest.raises(Damaged):
        ses.apply(p, p.hash(), ids=['alpha'])
    from vmm import cli

    def damaged(*a, **k):
        raise Damaged('state.json: Expecting value')
    real = cli.Ledger
    cli.Ledger = damaged                                   # any command that meets a damaged file
    try:
        assert cli.main(['--data', data.root, 'status', '--game', game]) == 2
    finally:
        cli.Ledger = real
    assert 'error: state.json: Expecting value' in capsys.readouterr().err


def test_the_exe_never_shows_a_raw_crash_box_in_command_mode(data, monkeypatch, capsys):
    """A 0.7.2 test build showed PyInstaller's 'Unhandled exception in script launcher' box: anything the commands don't expect is told and
    written to logs\\errors.txt instead, with exit code 1."""
    from vmm import __main__ as entry, cli, engine
    monkeypatch.setattr(engine, '_ensure_path', lambda: None)

    def boom(argv):
        raise RuntimeError('something nobody expected')
    monkeypatch.setattr(cli, 'main', boom)
    assert entry.main(['--data', data.root, 'status']) == 1
    err = capsys.readouterr().err
    assert 'something nobody expected' in err and 'errors.txt' in err
    log = open(os.path.join(data.root, 'logs', 'errors.txt'), encoding='utf-8').read()
    assert 'RuntimeError' in log and 'something nobody expected' in log
