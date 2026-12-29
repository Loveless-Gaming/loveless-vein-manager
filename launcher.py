# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""PyInstaller entry point (the package needs a real parent for its relative imports)."""
import sys

from vmm.__main__ import main

if __name__ == '__main__':
    sys.exit(main())
