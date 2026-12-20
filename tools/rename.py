"""Rename the product everywhere in one go.

    python tools/rename.py NewName [--dry-run] [--root PATH]

The current name is read from `aggregator/src/aggregator/branding.py` (APP_NAME). Every case variant is
rewritten in the text files of the repository (code, docs, CI, pyproject, uv.lock): `Name`, `NAME`/`NAME_`
(environment prefix) and `name`. Afterwards: run `uv lock` in `aggregator/`, rename the repository folder,
and rename the GitHub repository (`gh repo rename NewName`).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

BRANDING = Path("aggregator") / "src" / "aggregator" / "branding.py"
SKIP_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", ".superpowers", "node_modules"}
TEXT_SUFFIXES = {".py", ".md", ".toml", ".yml", ".yaml", ".json", ".txt", ".lock", ".cfg", ".ini", ".service", ".example", ""}


def current_name(root: Path) -> str:
    text = (root / BRANDING).read_text(encoding="utf-8")
    match = re.search(r'APP_NAME\s*=\s*"([^"]+)"', text)
    if not match:
        sys.exit(f"APP_NAME not found in {BRANDING}")
    return match.group(1)


def case_map(new: str):
    def replace(m: re.Match) -> str:
        word = m.group(0)
        if word.isupper() and len(word) > 1:
            return new.upper()
        if word[0].isupper():
            return new
        return new.lower()

    return replace


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rename the product everywhere.")
    parser.add_argument("name")
    parser.add_argument("--dry-run", action="store_true", help="list the files that would change")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)

    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", args.name):
        print("the name must be one word: letters and digits, starting with a letter", file=sys.stderr)
        return 2
    old = current_name(args.root)
    if old.lower() == args.name.lower() and old == args.name:
        print("nothing to do: that is already the name")
        return 0

    pattern = re.compile(re.escape(old), re.IGNORECASE)
    changed = []
    for path in sorted(args.root.rglob("*")):
        if not path.is_file() or any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix not in TEXT_SUFFIXES or path.resolve() == Path(__file__).resolve():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        new_text = pattern.sub(case_map(args.name), text)
        if new_text != text:
            changed.append(path.relative_to(args.root))
            if not args.dry_run:
                path.write_text(new_text, encoding="utf-8", newline="")

    for rel in changed:
        print(("would change " if args.dry_run else "changed ") + str(rel))
    if not args.dry_run:
        print("Next: `uv lock` in aggregator/, rename the repository folder and run `gh repo rename`.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
