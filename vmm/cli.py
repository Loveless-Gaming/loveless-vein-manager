# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Headless commands (also what the GUI calls). Every write needs the dry-run's hash:

  vmm status   [--game DIR]
  vmm import   --set FILE [--batch N]           unpack the set's archives into the library
  vmm plan     --set FILE --batch N [--game DIR]   dry-run: prints the plan and its hash
  vmm deploy   --set FILE --batch N --approve HASH [--game DIR]
  vmm undo     [TXN] [--game DIR] [--force]
  vmm verify   [--game DIR]
  vmm ledger   [--game DIR]
  vmm uninstall-all --approve HASH [--game DIR]    (without --approve: dry-run)
  vmm updates  [--set FILE] [--game DIR]           ask Nexus (public API, no key) which mods have newer files
"""
import argparse, os, sys

from . import APP_NAME, VERSION
from .core import DataRoot, Damaged, GuardError, find_game, is_game_root, vortex_files
from .deploy import DeployError, Ledger, apply, make_plan, recover, undo, verify
from .library import Library, LibraryError
from .manifest import ManifestError, ModSet, build_targets
from .nexus import NexusError


def _game(args):
    g = args.game or os.environ.get('VMM_GAME') or find_game()
    if not g:
        sys.exit('VEIN not found: pass --game')
    return os.path.abspath(g)


def _set(args):
    return ModSet.load(args.set)


def archive_dirs(ms, data=None):
    """Where a set's archives are looked for: the set's own archive_dirs (relative to the folder above the set file),
    then <data>/inbox (drop downloads there), then any 'archive_dirs' in settings.json. Missing folders are skipped."""
    base = os.path.dirname(os.path.abspath(ms.path)) if ms.path else os.getcwd()
    dirs = [os.path.normpath(os.path.join(base, '..', d)) if not os.path.isabs(d) else d for d in ms.raw.get('archive_dirs', [])]
    if data is not None:
        dirs.append(data.file('inbox'))
        dirs += data.settings().get('archive_dirs') or []
    return [d for d in dirs if os.path.isdir(d)]


def import_set(ms, lib, ids, out=print):
    dirs = archive_dirs(ms, lib.data if hasattr(lib, 'data') else None)
    for mid in ids:
        m = ms.by_id[mid]
        if lib.has(m['id'], m['version']):
            continue
        a = ms.find_archive(m, dirs)
        if not a:
            raise LibraryError('%s: archive %r not found. Put it in %s (looked in: %s)' % (
                mid, m.get('archive'), lib.data.file('inbox') if hasattr(lib, 'data') else 'the inbox folder',
                ', '.join(dirs) or 'nowhere'))
        rec = lib.import_archive(a, m['id'], m['version'], source={'nexus': m.get('nexus'), 'github': m.get('github')})
        out('imported %-28s %-22s %d files  sha256 %s' % (mid, m['version'], rec['files'], rec['sha256'][:12]))


def plan_for(ms, data, game, batch, lib=None):
    lib = lib or Library(data)
    ids = ms.ids_through(batch)
    import_set(ms, lib, ids, out=lambda *_: None)
    targets, notes = build_targets(ms, ids, lib, overlays=data.settings().get('overlays'))
    p = make_plan(game, targets, Ledger(data, game), label='%s batch<=%d' % (ms.name, batch), retire=ms.retire_through(batch))
    return p, notes


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if '--data' in argv[1:]:                      # accept --data after the command too
        i = argv.index('--data')
        argv = argv[i:i + 2] + argv[:i] + argv[i + 2:]
    ap = argparse.ArgumentParser(prog='vmm', description='%s %s' % (APP_NAME, VERSION))
    ap.add_argument('--data', help='data folder (default %%LOCALAPPDATA%%\\LovelessVein)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('status', 'plan', 'deploy', 'import', 'undo', 'verify', 'ledger', 'uninstall-all', 'check', 'fix', 'lastrun',
                 'export', 'updates'):
        s = sub.add_parser(name)
        s.add_argument('--game')
        if name in ('plan', 'deploy', 'import'):
            s.add_argument('--set', required=True)
            s.add_argument('--batch', type=int, required=name != 'import')
        if name in ('deploy', 'uninstall-all'):
            s.add_argument('--approve')
        if name in ('check', 'fix', 'updates'):
            s.add_argument('--set')
        if name == 'fix':
            s.add_argument('number', type=int, help='finding number from "vmm check"')
            s.add_argument('--choice', type=int)
            s.add_argument('--approve')
        if name == 'undo':
            s.add_argument('txn', nargs='?')
            s.add_argument('--force', action='store_true')
    args = ap.parse_args(argv)
    data = DataRoot(args.data)
    try:
        if args.cmd == 'status':
            g = _game(args)
            led = Ledger(data, g)
            print('%s %s   data: %s' % (APP_NAME, VERSION, data.root))
            print('game: %s (%s)' % (g, 'ok' if is_game_root(g) else 'NOT a VEIN folder'))
            v = vortex_files(g)
            print('vortex: %s' % ('%d deployment file(s): purge VEIN in Vortex before deploying' % len(v) if v else 'none'))
            print('managed: %d file(s) from %d mod(s)' % (len(led.files), len(led.mods())))
            for m, n in sorted(led.mods().items()):
                print('  %-30s %d' % (m, n))
            return 0
        if args.cmd == 'import':
            ms = _set(args)
            ids = ms.ids_through(args.batch) if args.batch else [m['id'] for m in ms.installable()]
            import_set(ms, Library(data), ids)
            return 0
        if args.cmd in ('plan', 'deploy'):
            from .session import Session
            g = _game(args)
            ses = Session(g, data, args.set)
            ms = ses.modset
            p = ses.plan_batch(args.batch)
            notes = getattr(p, 'notes', [])
            print(p.text(limit=60 if args.cmd == 'plan' else 20))
            for n in notes:
                print('  note: ' + n)
            if args.cmd == 'plan' or not args.approve:
                print('\nDry run only. To apply exactly this plan: --approve %s' % p.hash())
                return 0
            tid = ses.apply(p, args.approve, ids=ms.ids_through(args.batch))
            print('applied: transaction %s' % tid if tid else 'nothing to do')
            return 0
        if args.cmd == 'undo':
            g = _game(args)
            from .session import Session
            tid, skipped = Session(g, data).undo(args.txn, force=args.force)
            print('undone: %s' % tid)
            for s in skipped:
                print('  left alone (changed since): %s' % s)
            return 0
        if args.cmd == 'verify':
            g = _game(args)
            r = recover(data, g)
            if r:
                print('rolled back an interrupted transaction: %s' % r)
            v = verify(data, g)
            print('managed files ok: %d, changed: %d, missing: %d' % (v['ok'], len(v['changed']), len(v['missing'])))
            for x in v['changed'][:30]:
                print('  changed: ' + x)
            for x in v['missing'][:30]:
                print('  missing: ' + x)
            return 0
        if args.cmd == 'ledger':
            led = Ledger(data, _game(args))
            for t in led.txns:
                print('%s  %-12s %4d op(s)  %s' % (t['id'], t.get('state'), t.get('ops', 0), t.get('label', '')))
            return 0
        if args.cmd in ('check', 'fix'):
            from .session import Session
            from . import checks
            ses = Session(_game(args), data, args.set)
            F, _ = checks.run_all(ses.game, data, ses.modset, ses.ledger(), lib=ses.lib)
            if args.cmd == 'check':
                for i, f in enumerate(F, 1):
                    print('%2d [%s] %s%s' % (i, f.level, f.title, '   (fix available)' if f.fix else ''))
                    if f.detail:
                        print('      ' + f.detail)
                    for it in f.items[:8]:
                        print('        - %s' % it)
                    if f.fix and f.fix['action'] == 'choose':
                        for j, o in enumerate(f.fix['options']):
                            print('        option %d: %s' % (j, o.get('label', o)))
                return 0
            if not 1 <= args.number <= len(F):
                sys.exit('there is no finding %d (see "vmm check": %s)' % (
                    args.number, '1 to %d' % len(F) if F else 'it found nothing'))
            f = F[args.number - 1]
            if not f.fix:
                sys.exit('finding %d has no automatic fix' % args.number)
            plan, ids, desc = ses.plan_fix(f.fix, args.choice)
            print('Fix: %s\n%s' % (desc, plan.text()))
            if not args.approve:
                print('\nDry run only. To apply: --approve %s' % plan.hash())
                return 0
            print('applied: %s' % ses.apply_fix(plan, args.approve, ids))
            return 0
        if args.cmd == 'updates':
            from .session import Session
            from . import nexus, sources
            ses = Session(_game(args), data, args.set)
            on = set(ses.profile_ids())
            for mid, r in sorted(sources.check(ses, nexus.Client()).items(), key=lambda x: (x[0] not in on, x[0])):
                print('%-3s %-26s %-20s %s' % ('on' if mid in on else '', mid, ses.modset.by_id[mid]['version'], r['state'] + (
                    ': %s (%s), file %d' % (r['new']['name'], r['new']['version'], r['new']['file_id']) if r['new'] else '')))
            return 0
        if args.cmd == 'lastrun':
            from . import runreport
            print('\n'.join(runreport.summary_lines(runreport.last_run(_game(args)))))
            return 0
        if args.cmd == 'export':
            from . import runreport, checks
            g = _game(args)
            F, _ = checks.run_all(g, data, remember=False)
            print(runreport.export_help(g, data, F))
            return 0
        if args.cmd == 'uninstall-all':
            g = _game(args)
            p = make_plan(g, [], Ledger(data, g), label='uninstall all')
            print(p.text())
            if not args.approve:
                print('\nDry run only. To apply: --approve %s' % p.hash())
                return 0
            print('applied: %s' % apply(p, data, args.approve))
            return 0
    except (DeployError, GuardError, ManifestError, LibraryError, NexusError, Damaged) as e:
        print('error: %s' % e, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
