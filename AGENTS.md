# AGENTS.md: Faro

Read-only home-lab status aggregator and its clients. Public repository (MIT): nothing specific to a real environment goes in here.

## Start of a session
Read `README.md` and `docs/DESIGN.md` (the authority for behaviour). Private operational notes (addresses, deployment, hand-over) live outside this repository; ask the maintainer if you need them and never copy them in.

## Commands (from `aggregator/`)
- Tests: `uv run pytest -q` (must be green before calling anything done).
- Tokens: `uv run python -m aggregator.tokens_cli add|revoke|list NAME`.
- Run: `uv run python -m aggregator` with `FARO_*` variables.

## Rules
- Commits: author and committer are whoever configured `git config --local user.name` / `user.email`. No `Co-Authored-By` lines or tool attribution. Before pushing, check `git log --format='%an <%ae> | %cn <%ce>' origin/main..HEAD`.
- No push, tag, release or deployment unless the maintainer asks for it.
- No addresses, hostnames, topics, keys or tokens of any real site in the repo or in fixtures. Do not read `.env`, key or token files.
- Read-only: no call to a source writes anything (except PingPoint's `POST /api/login`). No response actions in v1.
- README and public docs are in English.
- TDD: write the failing test first; every review finding gets a regression test.
- Fixtures are written without a BOM (Windows PowerShell 5.1 adds one with `Set-Content -Encoding utf8`).
- The product name must not be hard-coded: in code and tests use `APP_NAME` / `ENV_PREFIX` from `aggregator/src/aggregator/branding.py`. The name may only appear there, in `pyproject.toml` and in the docs; `python tools/rename.py NewName` renames everything.
