"""Inspect distributions and smoke-test their installed interfaces."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile


def run(command, directory):
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    subprocess.run(command, cwd=directory, env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    args = parser.parse_args()
    wheels = list(args.dist.resolve().glob("*.whl"))
    sources = list(args.dist.resolve().glob("*.tar.gz"))
    if len(wheels) != 1 or len(sources) != 1:
        raise RuntimeError("Expected one wheel and one source distribution")
    with zipfile.ZipFile(wheels[0]) as archive:
        names = archive.namelist()
        assert "cudypy/py.typed" in names
        assert all(n.startswith("cudypy/") or ".dist-info/" in n for n in names)
    with tarfile.open(sources[0]) as archive:
        names = archive.getnames()
        forbidden = {
            "node_modules",
            ".venv",
            "apk-source",
            "__pycache__",
            "instance",
            "test-results",
            "playwright-report",
        }
        assert not any(forbidden.intersection(Path(n).parts) for n in names)
        assert not any(n.endswith((".sqlite3", ".sqlite3-wal", ".pyc")) for n in names)
        assert any(n.endswith("dashboard/frontend/package-lock.json") for n in names)
    with tempfile.TemporaryDirectory(prefix="cudypy-package-") as folder:
        directory = Path(folder)
        venv.EnvBuilder(with_pip=True).create(directory / "venv")
        python = (
            directory / "venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        )
        run([str(python), "-m", "pip", "install", str(wheels[0])], directory)
        run(
            [
                str(python),
                "-c",
                "import importlib.util; from cudypy import CudyRouter, AsyncCudyRouter; "
                "assert importlib.util.find_spec('aiohttp') is None; "
                "r=CudyRouter('http://192.0.2.1',auth_token='synthetic'); r.close()",
            ],
            directory,
        )
        run([str(python), "-m", "pip", "install", f"{wheels[0]}[async]"], directory)
        run(
            [
                str(python),
                "-c",
                "import asyncio; from cudypy import AsyncCudyRouter; "
                "r=AsyncCudyRouter('http://192.0.2.1',auth_token='synthetic'); asyncio.run(r.close())",
            ],
            directory,
        )
        run([str(python), "-m", "pip", "install", "--force-reinstall", str(sources[0])], directory)
        run(
            [str(python), "-c", "from cudypy import CudyRouter, AsyncCudyRouter, SystemStatus"],
            directory,
        )
    print("Wheel, source distribution, sync installation and async installation verified")


if __name__ == "__main__":
    main()
