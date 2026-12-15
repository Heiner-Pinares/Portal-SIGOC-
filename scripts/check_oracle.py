"""Verifica los pools Oracle de SIGOC sin realizar escrituras."""

from __future__ import annotations

import os
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

from wsgi import app  # noqa: E402


def main() -> int:
    pools = app.extensions.get("oracle_pools")
    if pools is None:
        print("ERROR: SIGOC esta en modo simulacion; no hay pools Oracle.")
        return 1

    failed = False
    try:
        for name in ("pvudb", "dwo"):
            result = pools.health(name)
            print(f"{name.upper()}: {result['message']}")
            if not result["ok"]:
                failed = True
    finally:
        pools.close()

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
