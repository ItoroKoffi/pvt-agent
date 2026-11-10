"""Run every post-hoc analysis script in order (analysis/README.md).

Each writes its tables to analysis/out/<name>.md. Read-only.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

SCRIPTS = ["false_fixes", "no_recovery_paths", "false_alarms", "unit_errors", "non_submits",
           "extras_15_9_19A", "escalations", "demo_values", "dev_vs_test", "sensitivity_15_9_19A"]

if __name__ == "__main__":
    for name in SCRIPTS:
        print(f"\n===== {name} =====\n", flush=True)
        importlib.import_module(name).main()
