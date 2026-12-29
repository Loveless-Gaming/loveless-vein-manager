# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Every test, in small groups that run side by side. Usage: .venv\\Scripts\\python tools\\run_tests.py [word in the file or test name ...]"""
import concurrent.futures as cf, os, re, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AT_ONCE, GROUP = 10, 5


def pytest(*args):
    try:
        r = subprocess.run([sys.executable, '-m', 'pytest', '-p', 'no:cacheprovider', *args], cwd=ROOT, capture_output=True, text=True, errors='replace', timeout=170)
        return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        return 99, 'TIMED OUT\n' + (e.stdout or b'').decode(errors='replace') if isinstance(e.stdout, bytes) else 'TIMED OUT\n%s' % e.stdout


def one(tests):
    t = time.time()
    return (tests,) + pytest('-q', '--tb=short', *tests) + (time.time() - t,)


start = time.time()
code, out = pytest('--collect-only', '-q', 'tests')
ids = [x.strip() for x in out.splitlines() if x.startswith('tests') and '::' in x]
if code or not ids:
    sys.exit('The tests could not be read:\n' + out[-4000:])
ids = [i for i in ids if len(sys.argv) < 2 or any(w in i for w in sys.argv[1:])]
files = {}
for i in ids:
    files.setdefault(i.split('::')[0], []).append(i)
groups = [t[n:n + GROUP] for t in files.values() for n in range(0, len(t), GROUP)]
passed, skipped, bad = 0, 0, []
with cf.ThreadPoolExecutor(AT_ONCE) as pool:
    for tests, code, out, took in pool.map(one, groups):
        last = (out.strip().splitlines() or ['?'])[-1]
        passed += int((re.search(r'(\d+) passed', last) or [0, 0])[1])
        skipped += int((re.search(r'(\d+) skipped', last) or [0, 0])[1])
        if code:
            bad.append(tests)
            print('%s\n%s\n' % (tests[0], out[-5000:]))
        elif took > 40:
            print('slow: %3.0fs %s' % (took, tests[0]))
print('%d of %d passed, %d skipped, %d group(s) with a failure, %.0fs' % (passed, len(ids), skipped, len(bad), time.time() - start))
sys.exit(bool(bad))
