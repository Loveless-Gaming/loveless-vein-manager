# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
"""Goes only into a build made with VMM_TESTING=1, for your own tests with your own Nexus key (vmm/nexus.py, keyed_downloads).
Never share such a build: Nexus Mods allows keys in shared programs only once the program is registered with them."""
import sys

sys.vmm_testing_build = True
