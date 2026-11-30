import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tools" / "rename.py"


def make_tree(root: Path) -> None:
    (root / "aggregator" / "src" / "aggregator").mkdir(parents=True)
    (root / "aggregator" / "src" / "aggregator" / "branding.py").write_text(
        'APP_NAME = "Acme"\nENV_PREFIX = "ACME_"\n', encoding="utf-8"
    )
    (root / "README.md").write_text("# Acme\nSet ACME_PORT. Package acme-ng and `acme`.\n", encoding="utf-8")
    (root / "aggregator" / "pyproject.toml").write_text('name = "acme"\n', encoding="utf-8")


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(TOOL), *args, "--root", str(root)], capture_output=True, text=True
    )


def test_rename_rewrites_every_case_variant(tmp_path):
    make_tree(tmp_path)
    result = run(tmp_path, "Beacon")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "aggregator" / "src" / "aggregator" / "branding.py").read_text(encoding="utf-8") == (
        'APP_NAME = "Beacon"\nENV_PREFIX = "BEACON_"\n'
    )
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == (
        "# Beacon\nSet BEACON_PORT. Package beacon-ng and `beacon`.\n"
    )
    assert (tmp_path / "aggregator" / "pyproject.toml").read_text(encoding="utf-8") == 'name = "beacon"\n'


def test_dry_run_changes_nothing(tmp_path):
    make_tree(tmp_path)
    before = (tmp_path / "README.md").read_text(encoding="utf-8")
    result = run(tmp_path, "Beacon", "--dry-run")
    assert result.returncode == 0
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == before
    assert "README.md" in result.stdout


def test_invalid_names_are_rejected(tmp_path):
    make_tree(tmp_path)
    for bad in ("two words", "9lives", "a/b", ""):
        assert run(tmp_path, bad).returncode != 0
    assert "Acme" in (tmp_path / "README.md").read_text(encoding="utf-8")
