"""Token management: python -m aggregator.tokens_cli [--file PATH] add|revoke|list [NAME]."""

from __future__ import annotations

import argparse
from pathlib import Path

from .auth import TokenStore
from .branding import ENV_PREFIX
from .config import Settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aggregator.tokens_cli")
    parser.add_argument("--file", type=Path, default=None, help=f"tokens file (default {ENV_PREFIX}TOKENS_FILE)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for cmd in ("add", "revoke"):
        sub.add_parser(cmd).add_argument("name")
    sub.add_parser("list")
    args = parser.parse_args(argv)

    store = TokenStore(args.file or Settings().tokens_file)
    if args.cmd == "add":
        try:
            token = store.add(args.name)
        except ValueError as exc:
            print(exc)
            return 1
        print(f"Token for {args.name} (shown only now):")
        print(token)
        return 0
    if args.cmd == "revoke":
        if store.revoke(args.name):
            print(f"Revoked: {args.name}")
            return 0
        print(f"Does not exist: {args.name}")
        return 1
    for name in store.names():
        print(name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
