# Contributing

Install development dependencies and run the offline test suite:

```sh
python -m pip install -e ".[dev]"
python -m pytest
```

Tests live in `tests/`, manual verification scripts in `tools/`, and usage
examples in `examples/`. The test suite runs offline with synthetic fixtures
and blocks unmocked HTTP requests.

## Manual read-only verification

From the project directory, with a token file stored outside the repository:

```sh
python -m tools.verify_read_only --url "$CUDY_ROUTER_URL" --token-file "$CUDY_TOKEN_FILE"
```

The script performs named status reads and reports response shapes. Optional
`--include-config`, `--client-mac`, and `--mesh-node` flags add selected reads.
Pass `--cellular-interface` with a known interface name for cellular
status/statistics (data-plan settings also require `--include-config`). The
script is strictly read-only and reports optional unsupported RPCs separately;
it exits 0 when the core system and device reads succeed.

## API and documentation updates

Update the [API reference](docs/api-reference.md) when changing public methods,
document RPC contracts in the relevant guide, and record router-specific
findings in [compatibility](docs/compatibility.md) and
[read coverage](docs/read-coverage.md).

## Packaging checks

Build the sdist and wheel with `python -m build` and verify them with
`python tools/check_package.py dist`. Tests and tools are included in the source
distribution, while the wheel contains only the `cudypy` package.

## Continuous integration

GitHub Actions runs the library suite on Python 3.10–3.14 on Linux and Python
3.13 on Windows, along with `ruff` and `mypy`. A packaging job builds both
distributions and tests fresh sync/async installations outside the source tree.

The dashboard job installs its backend dependencies, tests SQLite history and
collection behavior, checks Python formatting/lint, builds the TypeScript
frontend, and runs Playwright tests in demo mode. See
[dashboard development](dashboard/README.md#development) for local commands.
