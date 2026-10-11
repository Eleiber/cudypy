"""Run the local monitor."""

import argparse
from dataclasses import replace
from pathlib import Path

import uvicorn

from .app import create_app
from .settings import Settings


def main():
    parser = argparse.ArgumentParser(description="Cudy persistent router monitor")
    parser.add_argument("--demo", action="store_true", help="Use synthetic monitoring data")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    settings = Settings.from_env()
    if args.demo:
        settings = replace(settings, demo=True, database=Path("instance/demo.sqlite3"))
    if args.database:
        settings = replace(settings, database=args.database)
    uvicorn.run(create_app(settings), host="127.0.0.1", port=args.port, proxy_headers=False)


if __name__ == "__main__":
    main()
