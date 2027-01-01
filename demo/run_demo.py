"""End-to-end demo: record v1, release v1.1, then try to release v2.

    python demo/run_demo.py

It starts real HTTP servers on a free port and writes the reports to ``demo/output``.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

DEMO = Path(__file__).resolve().parent
sys.path.insert(0, str(DEMO.parent / "src"))

from driftguard.cli import main  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def shop(version: str) -> Iterator[None]:
    port = free_port()
    os.environ["SHOP_PORT"] = str(port)
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "shop_api:app", "--port", str(port),
         "--log-level", "warning"],
        cwd=DEMO,
        env=os.environ | {"SHOP_VERSION": version},
    )  # fmt: skip
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/openapi.json", timeout=1)
                break
            except (urllib.error.URLError, OSError):
                time.sleep(0.1)
        else:
            raise SystemExit("the demo shop did not start")
        yield
    finally:
        process.terminate()
        process.wait(timeout=10)


def run() -> int:
    shutil.rmtree(DEMO / "output", ignore_errors=True)
    config = ["-c", str(DEMO / "driftguard.toml")]

    print("\n=== 1. Record the contract that consumers rely on (v1) ===")
    with shop("v1"):
        main(["record", *config, "--label", "v1"])

    print("\n=== 2. Check v1.1, which only adds fields. Expected: PASS ===")
    with shop("v1.1"):
        additive = main(["check", *config, "--label", "v1.1", "--out", str(DEMO / "output/v1.1")])
        main(["record", *config, "--label", "v1.1"])

    print("\n=== 3. Check v2, the 'harmless cleanup'. Expected: FAIL ===")
    with shop("v2"):
        breaking = main(["check", *config, "--label", "v2", "--out", str(DEMO / "output/v2")])

    print("\n=== History ===")
    main(["history", *config])
    ok = (additive, breaking) == (0, 1)
    print(f"\nExit codes were {additive} and {breaking}; expected 0 and 1.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(run())
